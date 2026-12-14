import json
import cadquery as cq
import pytest
import numpy as np
from app.cam_validation.solid_comparison import Comparison, compare_programs, program_trace
from app.cam_validation.solid_reference import SolidReference, sample_points
from app.simulation.kinematics.interpreter import GCodeKinematicsInterpreter

NC = "(header)\nG21 G17 G90\nG0 X10 Y10 Z15\nN120 G1 Z0 F100\nG0 Z15\nM30"


@pytest.fixture
def model(tmp_path):
    part = cq.Workplane("XY").box(20, 20, 10).faces(">Z").workplane().hole(8)
    path = tmp_path / "test.step"
    cq.exporters.export(part, str(path))
    return path.read_bytes()


def make(*programs):
    return Comparison(
        programs=[dict(name=str(i), text=text, diameter=8) for i, text in enumerate(programs)],
        start=(0, 0, 15),
        hourly_rate=60,
    )


def test_candidates_and_source(model):
    options = make(NC, NC.replace("F100", "F50"), NC.replace("X10", "X4"), "G18")
    report = compare_programs(model, options)
    json.dumps(report, allow_nan=False)
    assert report["advisory_only"]
    assert report["reference"]["cad_mm3"] == pytest.approx(4000 - 160 * np.pi)
    good, slow, bad, unsupported = report["results"]
    assert good["remaining_mm3"] == good["overcut_mm3"] == 0
    assert good["pareto"] and not slow["pareto"] and slow["seconds"] > good["seconds"]
    assert not bad.get("pareto")
    assert bad["overcut_mm3"] > 0 and bad["remaining_mm3"] > 0
    assert bad["overcut_lines"] == [dict(line=4, mm3=bad["overcut_mm3"])]
    assert all(pt[3] == 4 for pt in bad["overcut"])
    assert "error" in unsupported
    assert good["path"][1][0] == 4


def test_offset_and_budget(model):
    opts = make(NC)
    opts.stock = (19, 20, 10)
    with pytest.raises(ValueError):
        SolidReference.load(model, opts)
    opts.stock = (10000, 10000, 10)
    with pytest.raises(ValueError):
        SolidReference.load(model, opts)
    opts.stock = (24, 24, 12)
    opts.origin = (-2, -2, 0)
    opts.offset = (2, 2, 0)
    opts.programs[0].diameter = 1
    assert "error" in compare_programs(model, opts)["results"][0]


def test_sweep_and_time(model):
    opts = make(NC.replace("Z0 F100", "X16 Y15 Z2"), NC.replace("Z0 F100", "Z9 F100\nG3 X12 Y12 I0 J2"))
    a, b = compare_programs(model, opts)["results"]
    assert a["cost"] is None and a["seconds"] is None
    assert b["cut_mm"] > 6
    m = np.ones((20, 20, 20), dtype=bool)
    assert len(sample_points(m, 100)) == 100


@pytest.mark.parametrize(
    "text",
    [
        "G91",
        "G1 X1 X2",
        "G0 G1 X2",
        "G1 X2 R3",
        "G81 X1 R3 Z-1 F10\nG80\nX2",
        "T01\nT02",
        "G0 X1",
        "G1 X1\nM30\nG0 Y1",
        "G1 X#1",
        "G2 X8 R2",
        "G2 X8 I1",
        pytest.param("G1 X0\n" * 15001, id="too-many-lines"),
    ],
)
def test_bad_programs(text):
    with pytest.raises(ValueError):
        program_trace(text, 1)


def test_arc_geometry_and_modal_coordinates():
    trace = GCodeKinematicsInterpreter().run("G0 X2 Y4 Z7\nG3 X6 R3\nG2 I2 J0\nG81 Y8 Z1 R9")
    arc, full = trace.records[1:3]
    assert arc.end == (6, 4, 7)
    assert min(p[1] for p in arc.points) < 4 and len(arc.points) < 18
    assert full.end == full.start and len(full.points) > 30
    assert trace.records[-2].end == (6, 8, 1)


def test_cycle_retracts_to_entry_plane():
    trace = program_trace("G0 Z20\nG0 Z8\nG98 G81 X2 R4 Z-1 F100\nY6\nG80\nM30", 1)
    assert trace.records[-1].end == (2, 6, 8)


def test_endpoint(model):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api.v1.cam_validation.routes import router, _solid_worker

    app = FastAPI()
    app.include_router(router)
    for route in router.routes:
        for dep in route.dependencies:
            app.dependency_overrides[dep.dependency] = lambda: True
    client = TestClient(app)

    def post(options, content=model):
        return client.post(
            router.prefix + "/solid-comparison",
            files={"file": ("a.step", content, "application/step")},
            data={"options": options},
        )

    options = make(NC).model_dump_json()
    assert post(options).json()["data"]["results"][0]["overcut_mm3"] == 0
    assert post("{}").json()["code"] != 0
    with _solid_worker:
        assert post(options).json()["code"] != 0
    assert post(options, b"not STEP").status_code >= 400
    assert post(make(NC).model_copy(update={"stock": (1, 1, 1)}).model_dump_json()).json()["code"] != 0


def test_resolution_and_alignment(model):
    from app.cam_validation.solid_reference import select_pitch

    options = make(NC)
    options.automatic = True
    report = compare_programs(model, options)
    assert report["reference"]["pitch"] == 0.25
    assert report["results"][0]["overcut_mm3"] == 0
    assert report["results"][0]["remaining_mm3"] == 0
    assert select_pitch(np.array([300, 200, 70]), 10) == 1.25
    with pytest.raises(ValueError):
        select_pitch(np.array([50000, 5000, 100]), 0.5)


def test_internal_void_and_shift(tmp_path):
    part = cq.Workplane("XY").box(20, 20, 20).cut(cq.Workplane("XY").box(6, 6, 6))
    path = tmp_path / "void.step"
    cq.exporters.export(part, str(path))
    opts = make(NC)
    opts.origin = (-10, -10, -10)
    ref = SolidReference.load(path.read_bytes(), opts)
    assert ref.inside.sum() == 8000 - 216
    assert not ref.inside[10, 10, 10]
    assert ref.inside[10, 10, 1] and ref.inside[10, 10, -1]
    assert ref.info["translation"] == pytest.approx([0] * 3, abs=1e-5)


def test_cycle_modal_limits():
    trace = program_trace("G90 G0 X1 Y2 Z10\nG81 Y3 Z1 R9 F100\nX4\nG80\nM30", 1)
    assert [r.end for r in trace.records if r.kind == "drill"] == [(1, 3, 1), (4, 3, 1)]
    for code in ("G81 Z1 R8", "G81 X1 R9 Z0\nZ2", "G2 X1 R2 I3", "O123 G1 X2"):
        with pytest.raises(ValueError):
            program_trace(code, 1)
    for code in ("G2 I4", "G0 X1\nY1"):
        with pytest.raises(ValueError):
            GCodeKinematicsInterpreter(max_trace_points=2).run(code)


def test_multi_tool_and_probes(model):
    code = "T1 M6\nG0 X10 Y10 Z15\nG1 Z5 F100\nG0 Z15\nT2 M6\nG1 Z0\nG0 Z15\nM30"
    opts = Comparison(
        start=(0, 0, 15),
        programs=[
            dict(name="multi", text=code, diameter=10, tools=[dict(number=1, diameter=4), dict(number=2, diameter=8)])
        ],
    )

    def result():
        return compare_programs(model, opts)["results"][0]

    good = result()
    assert good["pareto"] and good["tool_cut_mm"] == {"T1": 10, "T2": 15}
    opts.holder = (3, 16)
    from app.cam_validation.solid_comparison import Fixture

    opts.fixtures = [Fixture(corner=(16, 9, 10), size=(2, 2, 6)), Fixture(corner=(5, 4, 0), size=(2, 4, 12))]
    risky = result()
    assert not risky.get("pareto") and 6 in risky["interference"]["holder_stock"]
    assert 6 in risky["interference"]["holder_fixture"] and 6 in risky["interference"]["tool_fixture"]
    opts.programs[0].text = code.replace("T1 M6", "T1")
    assert "error" in result()
    opts.programs[0].text = code.replace("T2", "T3")
    assert "error" in result()
    opts.programs[0].tools.append(opts.programs[0].tools[0])
    assert "error" in result()


def test_rapid_stock_is_not_removed(model):
    opts = make(NC.replace("Z15", "Z5", 1), NC)
    bad, good = compare_programs(model, opts)["results"]
    assert bad["interference"] == {"rapid_stock": [3]}
    assert not bad.get("pareto") and good["pareto"]
    assert bad["raw_remaining_mm3"] == good["raw_remaining_mm3"]
    assert bad["raw_overcut_mm3"] == good["raw_overcut_mm3"]


def test_block_power_feedback(model):
    from app.cam_validation.solid_physics import Physics

    cfg = Physics(material="45steel", teeth=2, rpm=500, available_kw=10, stiffness_n_um=20, life_m=1)
    opts = make(NC.replace("N120", "S1000 M3\nN120"), NC, NC.replace("N120", "M5 N120"), NC.replace("N120", "S0 N120"))
    opts.physics = cfg
    a, b, c, d = compare_programs(model, opts)["results"]
    assert a["pareto"] and a["physics"]["complete"]
    row = a["physics"]["rows"][0]
    assert row["line"] == 5 and row["rpm_source"] == "S" and row["tooth_hz"] == pytest.approx(100 / 3)
    assert row["volume_mm3"] == 520
    assert row["kw"] == pytest.approx(2000 * 0.05 ** (-0.25) * 520 / 9e6)
    assert row["force_n"] == pytest.approx(row["torque_nm"] * 250)
    assert row["deflection_um"] == pytest.approx(row["force_n"] / 20)
    assert a["physics"]["energy_wh"] == pytest.approx(row["kw"] * 2.5)
    assert a["physics"]["life_pct"]["默认"] == pytest.approx(1.5)
    assert b["physics"]["rows"][0]["rpm_source"] == "input"
    for r in (c, d):
        assert r["physics"]["review"] and not r.get("pareto") and r["physics"]["energy_wh"] is None
    opts.physics = Physics(
        material="45steel",
        teeth=2,
        available_kw=0.01,
        torque_nm=0.01,
        stiffness_n_um=20,
        deflection_um=0.1,
        band_low_hz=33,
        band_high_hz=34,
        life_m=0.01,
    )
    a, b, *_ = compare_programs(model, opts)["results"]
    assert a["physics"]["flagged_lines"] == [5] and not a.get("pareto")
    assert len(a["physics"]["rows"][0]["issues"]) == 4
    assert b["physics"]["missing_lines"] == [4]


def test_no_material_and_repeated_cut(model):
    from app.cam_validation.solid_physics import Physics

    opts = make(NC.replace("M30", "G1 Z0\nM30"), NC.replace("Z0 F100", "Z12 F100"))
    opts.physics = Physics(material="copper", teeth=3, rpm=500, available_kw=5)
    a, b = compare_programs(model, opts)["results"]
    assert len(a["physics"]["rows"]) == 1
    assert b["physics"]["review"] and b["physics"]["max_kw"] is None
    for extra in [
        dict(material="bad"),
        dict(deflection_um=10),
        dict(band_low_hz=20),
        dict(band_low_hz=30, band_high_hz=20),
        dict(teeth=True),
    ]:
        with pytest.raises(ValueError):
            Physics(**(dict(material="45steel", teeth=2, available_kw=1) | extra))
