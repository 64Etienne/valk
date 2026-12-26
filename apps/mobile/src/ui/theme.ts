import { StyleSheet } from "react-native";

export const C = {
  bg: "#0b0b12",
  card: "#15151f",
  line: "#262635",
  text: "#f4f4f5",
  dim: "#a1a1b5",
  faint: "#8a8aa0",
  brand: "#7c3aed",
  brandSoft: "rgba(124,58,237,0.18)",
  brandText: "#c4b5fd",
  ok: "#34d399",
  warn: "#fbbf24",
  bad: "#f87171",
} as const;

export const ui = StyleSheet.create({
  screen: { flex: 1, backgroundColor: C.bg },
  content: { padding: 20, gap: 16 },
  h1: { color: C.text, fontSize: 30, fontWeight: "800", letterSpacing: -0.5 },
  h2: { color: C.text, fontSize: 18, fontWeight: "700" },
  body: { color: C.dim, fontSize: 15, lineHeight: 22 },
  small: { color: C.faint, fontSize: 13, lineHeight: 18 },
  card: { backgroundColor: C.card, borderRadius: 18, borderWidth: 1, borderColor: C.line, padding: 16, gap: 10 },
  primary: { backgroundColor: C.brand, borderRadius: 16, minHeight: 56, alignItems: "center", justifyContent: "center", paddingHorizontal: 24 },
  primaryText: { color: "#fff", fontSize: 17, fontWeight: "800" },
  secondary: { backgroundColor: C.brandSoft, borderRadius: 14, minHeight: 48, alignItems: "center", justifyContent: "center", paddingHorizontal: 20 },
  secondaryText: { color: C.brandText, fontSize: 15, fontWeight: "700" },
  pressed: { opacity: 0.75 },
  disabled: { opacity: 0.45 },
  input: { backgroundColor: C.bg, color: C.text, borderColor: C.line, borderWidth: 1, borderRadius: 12, paddingHorizontal: 14, minHeight: 48, fontSize: 15 },
});
