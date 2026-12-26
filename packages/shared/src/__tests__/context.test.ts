import { describe, it, expect } from "vitest";
import { captureContextSchema } from "../index";

describe("captureContextSchema", () => {
  it("accepte un contexte minimal (state seul)", () => {
    expect(captureContextSchema.parse({ state: "sober" }).state).toBe("sober");
  });
  it("accepte les champs optionnels", () => {
    const p = captureContextSchema.parse({ state: "test", drinks: 3, hoursAwake: 5, bacBreathalyzer: 0.04, localHour: 23, notes: "x" });
    expect(p.drinks).toBe(3);
    expect(p.bacBreathalyzer).toBe(0.04);
  });
  it("rejette un state inconnu", () => {
    expect(() => captureContextSchema.parse({ state: "drunk" })).toThrow();
  });
  it("rejette une heure hors plage", () => {
    expect(() => captureContextSchema.parse({ state: "sober", localHour: 25 })).toThrow();
  });
});
