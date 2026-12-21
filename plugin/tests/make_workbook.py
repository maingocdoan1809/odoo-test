"""Build the sample testcase workbook the tests use: one case over rows 5 to 9 with merged step and expected cells."""
import openpyxl


def sample(path):
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "TC"
    sheet["A1"], sheet["A2"] = "Sales test cases", "Version 1"
    for col, head in zip("BCDE", ("ID", "Title", "Steps", "Expected")):
        sheet[f"{col}4"] = head
    sheet["B5"], sheet["C5"] = "TC-SO-01", "Xác nhận báo giá"
    sheet["D5"] = "1. Mở Bán hàng > Báo giá\n2. Tạo báo giá mới, chọn KH\n3. Xác nhận"
    sheet["E5"] = "1. Danh sách báo giá hiện\n2. Form mở ở Nháp\n3. Trạng thái Đã xác nhận"
    sheet.merge_cells("D5:D9")
    sheet.merge_cells("E5:E9")
    hidden = book.create_sheet("Notes")
    hidden["A1"] = "internal"
    hidden.sheet_state = "hidden"
    book.save(path)
    return path
