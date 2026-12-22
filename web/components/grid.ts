"use client";

import {
  AllCommunityModule,
  ModuleRegistry,
  themeQuartz,
} from "ag-grid-community";

let registered = false;
export function registerGrid(): void {
  if (!registered) {
    ModuleRegistry.registerModules([AllCommunityModule]);
    registered = true;
  }
}

/** AG Grid theme matched to the app: Geist, slate borders, teal accent. */
export const gridTheme = themeQuartz.withParams({
  fontFamily: "var(--font-geist), ui-sans-serif, system-ui, sans-serif",
  fontSize: 13,
  headerFontWeight: 600,
  headerBackgroundColor: "#f8fafc",
  headerTextColor: "#64748b",
  borderColor: "#e2e8f0",
  rowBorder: { color: "#f1f5f9" },
  rowHoverColor: "#eef5f5",
  selectedRowBackgroundColor: "#e2edee",
  accentColor: "#014751",
  wrapperBorderRadius: 8,
  rowHeight: 36,
  headerHeight: 38,
});
