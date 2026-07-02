// @vitest-environment node
import { describe, it, expect, beforeAll } from "vitest";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

process.env.VALK_DB_PATH = join(mkdtempSync(join(tmpdir(), "valk-corpus-")), "db.sqlite");
process.env.VALK_DEBUG_KEY = "testkey";

function seed(id: string) {
  return {
    id,
    sessionId: "s",
    createdAt: 1,
    clipPath: "/x.mov",
    size: 1,
    sidecar: {} as never,
    timeMap: { a: 1, b: 0, anchors: 2, status: "verified" as const },
    status: "verified",
    analysis: null,
    calibration: null,
    context: null,
  };
}

describe("/api/corpus + /api/captures/[id]/context", () => {
  beforeAll(async () => {
    const { getStore } = await import("@/lib/observability/db");
    getStore().insertCapture(seed("cap-a"));
    getStore().setCaptureContext("cap-a", { state: "sober", localHour: 10 });
  });

  it("GET corpus (gaté) renvoie les lignes aplaties", async () => {
    const { GET } = await import("../route");
    const no = await GET(new Request("http://localhost/api/corpus"));
    expect(no.status).toBe(401);
    const res = await GET(new Request("http://localhost/api/corpus?key=testkey"));
    const j = await res.json();
    expect(j.rows.length).toBeGreaterThanOrEqual(1);
    const row = j.rows.find((r: { id: string }) => r.id === "cap-a");
    expect(row.state).toBe("sober");
    expect(row.syncStatus).toBe("verified");
  });

  it("GET corpus?format=csv renvoie un CSV avec entêtes", async () => {
    const { GET } = await import("../route");
    const res = await GET(new Request("http://localhost/api/corpus?key=testkey&format=csv"));
    const txt = await res.text();
    expect(res.headers.get("content-type")).toContain("text/csv");
    expect(txt.split("\n")[0]).toContain("state");
  });

  it("POST context édite le contexte", async () => {
    const { POST } = await import("../../captures/[id]/context/route");
    const req = new Request("http://localhost/api/captures/cap-a/context", {
      method: "POST",
      headers: { "x-valk-debug-key": "testkey", "content-type": "application/json" },
      body: JSON.stringify({ state: "test", drinks: 3, bacBreathalyzer: 0.05 }),
    });
    const res = await POST(req, { params: Promise.resolve({ id: "cap-a" }) });
    expect((await res.json()).ok).toBe(true);
    const { getStore } = await import("@/lib/observability/db");
    expect(getStore().getCapture("cap-a")?.context?.drinks).toBe(3);
  });
});
