# Windows 桌面物理估算预览版

当前源码基线为 0.1.0，保留原应用标识。已有 2.8.0 预览安装文件属于旧开发线，操作系统可能将 0.1.0 识别为降级，建议在空白验收环境验证。构建不会安装应用或连接设备。物理参数、适用范围和误差口径见[实体对比说明](api/solid-comparison.md)。

## 资源来源

Tauri 发布前执行 `npm run runtime:stage`，脚本为 engineering/python/scripts/stage_desktop.py。要求已有可用的 desktop_runtime/runtime 及 runtime.json，且依赖清单和约束文件的 SHA-256 与构建运行时的记录一致。已有开发运行时只读取解释器、库和构建清单。重新生成完整解释器需要独立的干净目录，build_desktop_runtime.py 检出已有后端用户数据时会在清理之前退出。

- 发布后端从 engineering/python 下的 app、plugins、alembic、config 和入口、迁移配置、依赖清单复制。跳过点文件、测试目录、缓存、日志、常见数据库及证书文件。需另行审查新增资源，文件名过滤无法替代内容审查。
- 脚本在临时目录用嵌入解释器运行 CAD 与物理探针，合成通孔 STEP、计算材料去除并检查功率和方案筛选。验证成功后才替换 desktop_staging，失败时保留上次副本。该目录只用于生成文件，禁止在其中存放业务数据。
- Tauri 资源映射分别指向解释器目录、runtime.json 和 desktop_staging/backend。开发用 desktop_runtime/backend、日志、账号状态和输出目录不作为安装资源。开发机首次直接执行 Cargo 或 Tauri 开发构建前应先生成暂存目录。

## 本地复验

在工程根目录运行，已有依赖和 Windows 构建工具链时可使用下列命令。使用新的 CARGO_TARGET_DIR 可避免旧版本目录中的运行数据混入验收过程。

```powershell
Push-Location engineering
$env:CARGO_TARGET_DIR = Join-Path $PWD "src-tauri/target/physics-preview"
npm.cmd run runtime:stage
npm.cmd run tauri:build -- --bundles nsis
Get-ChildItem "$env:CARGO_TARGET_DIR/release/bundle/nsis" -Filter "*.exe" | Get-FileHash -Algorithm SHA256
Pop-Location
```

需检查每步退出码。核对生成的 release/desktop_runtime/backend 与 desktop_staging/backend 文件列表和散列，确认首启前没有本机账号、日志或数据库。探针通过只验证相应的计算路径。

## 正式发布前的独立验收

1. 在空白 Windows 环境验证安装、首次运行、登录、权限、关停、重启、更新和卸载。使用隔离测试账号核对实体对比读写权限边界。
2. 记录机床、材料、刀具、工件版本和测量时间窗。逐段对比净切削功率，分别记录实测运动时间与总周期，保留独立验证样本。对多刀不同刃数、颤振、真实磨损、整机多轴干涉另行验证。
3. 核对构建来源、签名、散列和回滚流程。未完成现场和质量验收前不得把该分析报告当作机床下发凭证。
