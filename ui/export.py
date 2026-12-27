import io

import pandas as pd


def to_csv(df: pd.DataFrame) -> bytes:
    # The BOM makes Excel read ₹ and non-English text correctly.
    return df.to_csv(index=False).encode("utf-8-sig")


def to_excel(df: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name="data")
        sheet = writer.sheets["data"]
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
        for column in sheet.columns:
            width = max(len(str(c.value or "")) for c in column)
            sheet.column_dimensions[column[0].column_letter].width = min(width + 2, 60)
        sheet.freeze_panes = "A2"
    return buffer.getvalue()
