/** Trial balance file and paste parsing for the Books step. Amounts stay strings; the API
 * parses them as decimals. */

export type Amount = { debit: string; credit: string };
export type TbRow = {
  account: string;
  acct_type: string;
  py_fye: Amount;
  py_ytd: Amount;
  cy_ytd: Amount;
};

/** Strip $ and thousands separators so the server sees plain decimals. */
export function cleanAmount(v: string): string {
  return v.replace(/[$,\s]/g, "").trim();
}

/** Split CSV or tab-separated text (Excel paste) into cells, honoring quoted fields. */
export function parseDelimited(text: string): string[][] {
  const lines = text
    .replace(/\r\n?/g, "\n")
    .split("\n")
    .filter((l) => l.trim() !== "");
  const tab = lines.some((l) => l.includes("\t"));
  return lines.map((line) => {
    if (tab) return line.split("\t").map((c) => c.trim());
    const out: string[] = [];
    let cur = "";
    let quoted = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (quoted) {
        if (ch === '"' && line[i + 1] === '"') {
          cur += '"';
          i++;
        } else if (ch === '"') quoted = false;
        else cur += ch;
      } else if (ch === '"') quoted = true;
      else if (ch === ",") {
        out.push(cur.trim());
        cur = "";
      } else cur += ch;
    }
    out.push(cur.trim());
    return out;
  });
}

/**
 * Rows to trial balance lines. Columns: Account, Account type, then debit and credit for the
 * prior year end, prior year YTD and current YTD. The type column may be left out (7 columns).
 */
export function rowsFromCells(cells: string[][]): {
  rows: TbRow[];
  errors: string[];
} {
  const rows: TbRow[] = [];
  const errors: string[] = [];
  cells.forEach((raw, i) => {
    const c = [...raw];
    while (c.length > 1 && !c[c.length - 1]) c.pop();
    if (i === 0 && /account/i.test(c[0] ?? "")) return; // header row
    if (c.every((x) => !x)) return;
    if (/^total/i.test(c[0] ?? "")) return;
    const second = cleanAmount(c[1] ?? "");
    const withType =
      c.length >= 8 || (second !== "" && Number.isNaN(Number(second)));
    const amounts = withType ? c.slice(2, 8) : c.slice(1, 7);
    if (c.length > 8 || amounts.every((x) => !x)) {
      errors.push(
        `Line ${i + 1}: expected Account, Type, then a debit and credit for 3 periods; found ${c.length} columns.`,
      );
      return;
    }
    const a = amounts.map(cleanAmount);
    rows.push({
      account: c[0] ?? "",
      acct_type: withType ? (c[1] ?? "") : "",
      py_fye: { debit: a[0] ?? "", credit: a[1] ?? "" },
      py_ytd: { debit: a[2] ?? "", credit: a[3] ?? "" },
      cy_ytd: { debit: a[4] ?? "", credit: a[5] ?? "" },
    });
  });
  return { rows, errors };
}
