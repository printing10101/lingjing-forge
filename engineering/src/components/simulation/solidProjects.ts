import type { Candidate, PhysicsInput, Feedback } from "./solidTypes";

export interface SolidProject {
  name: string;
  updated: number;
  physics: PhysicsInput | null;
  feedback: Feedback[];
  start: number[];
  fixtures: { corner: number[]; size: number[] }[];
  holder: number[] | null;
  automaticSave?: boolean;
  programs: Candidate[];
  model: File | null;
  automatic: boolean;
  pitch: number;
  origin: number[];
  offset: number[];
  stock: number[];
  custom: boolean;
  hourlyRate: number | null;
  rapid: number;
}

export function project(
  action: "history" | "save" | "open" | "list" | "delete",
  name = "",
  data?: SolidProject,
  version?: number,
): Promise<SolidProject | string[] | undefined> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open("lingjing-cam-workbench", 2);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains("projects"))
        request.result.createObjectStore("projects", { keyPath: "name" });
      request.result.createObjectStore("versions");
    };
    request.onblocked = () => reject(new Error("请关闭其他旧版工作台窗口"));
    request.onerror = () => reject(request.error);
    request.onsuccess = () => {
      const db = request.result;
      const tx = db.transaction(
        ["projects", "versions"],
        action === "save" || action === "delete" ? "readwrite" : "readonly",
      );
      const store = tx.objectStore("projects");
      const versions = tx.objectStore("versions");
      const range = IDBKeyRange.bound(
        [name, 0],
        [name, Number.MAX_SAFE_INTEGER],
      );
      let output: SolidProject | string[] | undefined;
      if (action === "list") {
        const keys = store.getAllKeys();
        keys.onsuccess = () => {
          output = keys.result as string[];
        };
      } else if (action === "history" || action === "delete") {
        const keys = versions.getAllKeys(range);
        keys.onsuccess = () => {
          if (action === "delete") {
            store.delete(name);
            versions.delete(range);
          } else
            output = keys.result
              .map((k) => String((k as number[])[1]))
              .reverse();
        };
      } else if (action === "open") {
        const item =
          version === undefined
            ? store.get(name)
            : versions.get([name, version]);
        item.onsuccess = () => {
          output = item.result;
        };
      } else if (data) {
        const previous = store.get(name);
        previous.onsuccess = () => {
          const old = previous.result as SolidProject | undefined;
          if (old && (!data.automaticSave || !old.automaticSave)) {
            versions.put(old, [name, old.updated]);
            const keys = versions.getAllKeys(range);
            keys.onsuccess = () =>
              keys.result.slice(0, -5).forEach((key) => versions.delete(key));
          }
          store.put(data);
        };
      }
      tx.oncomplete = () => {
        db.close();
        resolve(output);
      };
      tx.onabort = () => {
        db.close();
        reject(tx.error);
      };
    };
  });
}
