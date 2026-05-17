from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from io import BytesIO
from datetime import date

PRIMARY = "1E50A0"
LIGHT_BLUE = "DCE6F5"
WHITE = "FFFFFF"
DARK = "1a1a1a"

def header_style(ws, row, cols):
    for col in range(1, cols + 1):
        cell = ws.cell(row=row, column=col)
        cell.font = Font(bold=True, color=WHITE, size=11)
        cell.fill = PatternFill("solid", fgColor=PRIMARY)
        cell.alignment = Alignment(horizontal="center", vertical="center")

def money(val):
    return f"R{val:,.2f}" if val is not None else "R0.00"

def auto_width(ws):
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            try:
                if cell.value:
                    max_len = max(max_len, len(str(cell.value)))
            except:
                pass
        ws.column_dimensions[col_letter].width = min(max_len + 4, 50)

def shade_rows(ws, start_row, end_row, cols):
    for r in range(start_row, end_row + 1):
        if r % 2 == 0:
            for c in range(1, cols + 1):
                ws.cell(row=r, column=c).fill = PatternFill("solid", fgColor=LIGHT_BLUE)

def generate_full_report(db) -> BytesIO:
    from models import Order, Payment, Delivery, TLBBooking, Product, PriceTier, JournalEntry, Account
    from gl.service import get_trial_balance, get_profit_loss, get_ar_aging
    from sqlalchemy import func

    wb = Workbook()

    # ── Sheet 1: Summary ──────────────────────────────────────────────────────
    ws = wb.active
    ws.title = "Summary"
    ws.append(["LOGISTICS COMPANY - FINANCIAL SUMMARY"])
    ws["A1"].font = Font(bold=True, size=16, color=PRIMARY)
    ws.append([f"Generated: {date.today().strftime('%d %B %Y')}"])
    ws.append([])

    total_revenue = db.query(func.coalesce(func.sum(Order.total_zar), 0)).filter(Order.status != "cancelled").scalar()
    total_paid = db.query(func.coalesce(func.sum(Payment.amount_zar), 0)).scalar()
    total_orders = db.query(Order).count()
    outstanding = total_revenue - total_paid

    ws.append(["Metric", "Value"])
    header_style(ws, 4, 2)
    ws.append(["Total Revenue (confirmed orders)", money(total_revenue)])
    ws.append(["Total Payments Received", money(total_paid)])
    ws.append(["Outstanding Balance", money(outstanding)])
    ws.append(["Total Orders", total_orders])
    shade_rows(ws, 5, 8, 2)
    auto_width(ws)

    # ── Sheet 2: Orders ───────────────────────────────────────────────────────
    ws2 = wb.create_sheet("Orders")
    headers = ["Order No.", "Customer", "Date", "Status", "Total (ZAR)", "Paid (ZAR)", "Balance (ZAR)", "Notes"]
    ws2.append(headers)
    header_style(ws2, 1, len(headers))
    orders = db.query(Order).order_by(Order.order_date.desc()).all()
    for i, o in enumerate(orders, 2):
        paid = sum(p.amount_zar for p in o.payments)
        ws2.append([
            o.order_number, o.customer.name, str(o.order_date),
            o.status, o.total_zar, paid, o.total_zar - paid, o.notes or ""
        ])
    shade_rows(ws2, 2, len(orders) + 1, len(headers))
    auto_width(ws2)

    # ── Sheet 3: Order Items ──────────────────────────────────────────────────
    ws3 = wb.create_sheet("Order Items")
    headers3 = ["Order No.", "Customer", "Product", "Tier", "Qty", "Unit Price", "Line Total"]
    ws3.append(headers3)
    header_style(ws3, 1, len(headers3))
    row = 2
    for o in orders:
        for item in o.items:
            ws3.append([
                o.order_number, o.customer.name,
                item.product.name, item.price_tier.tier_label,
                item.quantity, money(item.unit_price_zar), money(item.line_total_zar)
            ])
            row += 1
    shade_rows(ws3, 2, row, len(headers3))
    auto_width(ws3)

    # ── Sheet 4: Deliveries ───────────────────────────────────────────────────
    ws4 = wb.create_sheet("Deliveries")
    headers4 = ["Order No.", "Customer", "Scheduled Date", "Actual Date", "Driver", "Vehicle", "Status"]
    ws4.append(headers4)
    header_style(ws4, 1, len(headers4))
    deliveries = db.query(Delivery).all()
    for i, d in enumerate(deliveries, 2):
        ws4.append([
            d.order.order_number, d.order.customer.name,
            str(d.scheduled_date), str(d.actual_date) if d.actual_date else "",
            d.driver_name or "", d.vehicle_reg or "", d.status
        ])
    shade_rows(ws4, 2, len(deliveries) + 1, len(headers4))
    auto_width(ws4)

    # ── Sheet 5: TLB Jobs ─────────────────────────────────────────────────────
    ws5 = wb.create_sheet("TLB Jobs")
    headers5 = ["ID", "Customer", "Date", "Hours", "Rate Type", "Diesel", "Total (ZAR)", "Status"]
    ws5.append(headers5)
    header_style(ws5, 1, len(headers5))
    tlbs = db.query(TLBBooking).all()
    for i, t in enumerate(tlbs, 2):
        ws5.append([
            f"TLB-{t.id}", t.customer.name, str(t.booking_date),
            t.hours_billed, t.rate_type,
            "Yes" if t.diesel_included else "No",
            money(t.total_zar), t.status
        ])
    shade_rows(ws5, 2, len(tlbs) + 1, len(headers5))
    auto_width(ws5)

    # ── Sheet 6: Payments ─────────────────────────────────────────────────────
    ws6 = wb.create_sheet("Payments")
    headers6 = ["ID", "Order No.", "Amount (ZAR)", "Date", "Method", "Reference"]
    ws6.append(headers6)
    header_style(ws6, 1, len(headers6))
    payments = db.query(Payment).order_by(Payment.payment_date.desc()).all()
    for i, p in enumerate(payments, 2):
        ws6.append([
            p.id,
            p.order.order_number if p.order else f"TLB-{p.tlb_booking_id}",
            money(p.amount_zar), str(p.payment_date), p.method, p.reference or ""
        ])
    shade_rows(ws6, 2, len(payments) + 1, len(headers6))
    auto_width(ws6)

    # ── Sheet 7: Price List ───────────────────────────────────────────────────
    ws7 = wb.create_sheet("Price List")
    headers7 = ["Product", "Category", "Tier", "Quantity", "Price (ZAR)"]
    ws7.append(headers7)
    header_style(ws7, 1, len(headers7))
    tiers = db.query(PriceTier).filter(PriceTier.effective_to == None).join(Product).filter(Product.is_active == True).all()
    for i, t in enumerate(tiers, 2):
        ws7.append([
            t.product.name, t.product.category,
            t.tier_label, t.quantity, money(t.price_zar)
        ])
    shade_rows(ws7, 2, len(tiers) + 1, len(headers7))
    auto_width(ws7)

    # ── Sheet 8: Trial Balance ────────────────────────────────────────────────
    ws8 = wb.create_sheet("Trial Balance")
    ws8.append([f"TRIAL BALANCE - As of {date.today().strftime('%d %B %Y')}"])
    ws8["A1"].font = Font(bold=True, size=14, color=PRIMARY)
    ws8.append([])
    headers8 = ["Code", "Account Name", "Type", "Debit (ZAR)", "Credit (ZAR)", "Net"]
    ws8.append(headers8)
    header_style(ws8, 3, len(headers8))
    tb = get_trial_balance(db)
    total_d, total_c = 0, 0
    for i, row in enumerate(tb, 4):
        ws8.append([
            row["code"], row["name"], row["account_type"],
            money(row["total_debit"]) if row["total_debit"] else "",
            money(row["total_credit"]) if row["total_credit"] else "",
            money(row["net"])
        ])
        total_d += row["total_debit"]
        total_c += row["total_credit"]
    ws8.append([])
    ws8.append(["", "TOTALS", "", money(total_d), money(total_c), ""])
    last = ws8.max_row
    for c in range(1, 7):
        ws8.cell(row=last, column=c).font = Font(bold=True)
    shade_rows(ws8, 4, last - 2, len(headers8))
    auto_width(ws8)

    # ── Sheet 9: Profit & Loss ────────────────────────────────────────────────
    ws9 = wb.create_sheet("Profit & Loss")
    ws9.append([f"PROFIT & LOSS STATEMENT - As of {date.today().strftime('%d %B %Y')}"])
    ws9["A1"].font = Font(bold=True, size=14, color=PRIMARY)
    ws9.append([])
    pl = get_profit_loss(db)
    ws9.append(["REVENUE"])
    ws9.cell(ws9.max_row, 1).font = Font(bold=True, color=PRIMARY)
    ws9.append(["Code", "Account", "Amount (ZAR)"])
    header_style(ws9, ws9.max_row, 3)
    for r in pl["revenue"]:
        ws9.append([r["code"], r["name"], money(r["amount"])])
    ws9.append(["", "Total Revenue", money(pl["total_revenue"])])
    ws9.cell(ws9.max_row, 2).font = Font(bold=True)
    ws9.append([])
    ws9.append(["EXPENSES"])
    ws9.cell(ws9.max_row, 1).font = Font(bold=True, color=PRIMARY)
    ws9.append(["Code", "Account", "Amount (ZAR)"])
    header_style(ws9, ws9.max_row, 3)
    for e in pl["expenses"]:
        ws9.append([e["code"], e["name"], money(e["amount"])])
    ws9.append(["", "Total Expenses", money(pl["total_expenses"])])
    ws9.cell(ws9.max_row, 2).font = Font(bold=True)
    ws9.append([])
    ws9.append(["", "NET PROFIT / (LOSS)", money(pl["net_profit"])])
    ws9.cell(ws9.max_row, 2).font = Font(bold=True, size=12)
    auto_width(ws9)

    # ── Sheet 10: AR Aging ────────────────────────────────────────────────────
    ws10 = wb.create_sheet("AR Aging")
    ws10.append([f"ACCOUNTS RECEIVABLE AGING - {date.today().strftime('%d %B %Y')}"])
    ws10["A1"].font = Font(bold=True, size=14, color=PRIMARY)
    ws10.append([])
    headers10 = ["Customer","Order No.","Date","Total","Paid","Balance","Current (0-30d)","31-60d","61-90d","90d+"]
    ws10.append(headers10)
    header_style(ws10, 3, len(headers10))
    aging = get_ar_aging(db)
    for i, row in enumerate(aging, 4):
        ws10.append([
            row["customer"], row["order_number"], row["order_date"],
            money(row["total"]), money(row["paid"]), money(row["balance"]),
            money(row["current"]), money(row["days_31_60"]),
            money(row["days_61_90"]), money(row["days_90_plus"])
        ])
    shade_rows(ws10, 4, 3 + len(aging), len(headers10))
    auto_width(ws10)

    # ── Sheet 11: General Ledger ──────────────────────────────────────────────
    ws11 = wb.create_sheet("General Ledger")
    headers11 = ["Date", "Ref", "Account Code", "Account", "Description", "Debit (ZAR)", "Credit (ZAR)"]
    ws11.append(headers11)
    header_style(ws11, 1, len(headers11))
    entries = db.query(JournalEntry).order_by(JournalEntry.entry_date, JournalEntry.transaction_ref).all()
    for i, e in enumerate(entries, 2):
        ws11.append([
            str(e.entry_date), e.transaction_ref,
            e.account.code, e.account.name, e.description,
            money(e.debit_zar) if e.debit_zar else "",
            money(e.credit_zar) if e.credit_zar else "",
        ])
    shade_rows(ws11, 2, len(entries) + 1, len(headers11))
    auto_width(ws11)

    output = BytesIO()
    wb.save(output)
    output.seek(0)
    return output
