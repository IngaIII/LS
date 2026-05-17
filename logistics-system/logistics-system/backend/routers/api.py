from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from sqlalchemy import func
from datetime import date
from typing import Optional
from pydantic import BaseModel
from database import get_db
from auth import verify_password, create_token, get_current_user, require_admin, hash_password
from models import User, Customer, Product, PriceTier, Order, OrderItem, Delivery, TLBBooking, Payment, Account, JournalEntry
import gl.service as gl

router = APIRouter()

# ── Auth ──────────────────────────────────────────────────────────────────────
@router.post("/auth/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter_by(username=form.username, is_active=True).first()
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_token({"sub": user.username})
    return {"access_token": token, "token_type": "bearer", "role": user.role, "full_name": user.full_name}

@router.get("/auth/me")
def me(current_user=Depends(get_current_user)):
    return {"id": current_user.id, "username": current_user.username,
            "full_name": current_user.full_name, "role": current_user.role}

# ── Customers ─────────────────────────────────────────────────────────────────
class CustomerIn(BaseModel):
    name: str; phone: Optional[str]=None; email: Optional[str]=None
    address: Optional[str]=None; notes: Optional[str]=None

@router.get("/customers")
def list_customers(search: Optional[str]=None, db: Session=Depends(get_db), _=Depends(get_current_user)):
    q = db.query(Customer)
    if search:
        q = q.filter(Customer.name.ilike(f"%{search}%"))
    return [{"id":c.id,"name":c.name,"phone":c.phone,"email":c.email,"address":c.address} for c in q.order_by(Customer.name).all()]

@router.post("/customers")
def create_customer(data: CustomerIn, db: Session=Depends(get_db), _=Depends(get_current_user)):
    c = Customer(**data.dict())
    db.add(c); db.commit(); db.refresh(c)
    return {"id":c.id,"name":c.name}

@router.get("/customers/{cid}")
def get_customer(cid: int, db: Session=Depends(get_db), _=Depends(get_current_user)):
    c = db.query(Customer).get(cid)
    if not c: raise HTTPException(404)
    orders = [{"id":o.id,"order_number":o.order_number,"status":o.status,"total_zar":o.total_zar,"order_date":str(o.order_date)} for o in c.orders]
    return {"id":c.id,"name":c.name,"phone":c.phone,"email":c.email,"address":c.address,"notes":c.notes,"orders":orders}

@router.put("/customers/{cid}")
def update_customer(cid: int, data: CustomerIn, db: Session=Depends(get_db), _=Depends(get_current_user)):
    c = db.query(Customer).get(cid)
    if not c: raise HTTPException(404)
    for k,v in data.dict().items(): setattr(c,k,v)
    db.commit()
    return {"id":c.id,"name":c.name}

# ── Products & Pricing ────────────────────────────────────────────────────────
@router.get("/products")
def list_products(db: Session=Depends(get_db), _=Depends(get_current_user)):
    products = db.query(Product).filter_by(is_active=True).order_by(Product.name).all()
    result = []
    for p in products:
        tiers = db.query(PriceTier).filter_by(product_id=p.id, effective_to=None).all()
        result.append({
            "id":p.id,"name":p.name,"category":p.category,"unit":p.unit,
            "tiers":[{"id":t.id,"tier_label":t.tier_label,"quantity":t.quantity,"price_zar":t.price_zar} for t in tiers]
        })
    return result

@router.get("/pricelist")
def price_list(db: Session=Depends(get_db), _=Depends(get_current_user)):
    tiers = db.query(PriceTier).filter_by(effective_to=None).join(Product).filter(Product.is_active==True).order_by(Product.name).all()
    return [{"product":t.product.name,"category":t.product.category,"tier":t.tier_label,"price_zar":t.price_zar} for t in tiers]

class PriceTierIn(BaseModel):
    tier_label: str; quantity: float; price_zar: float

@router.post("/products/{pid}/prices")
def add_price(pid: int, data: PriceTierIn, db: Session=Depends(get_db), _=Depends(require_admin)):
    # Expire old tier with same label
    old = db.query(PriceTier).filter_by(product_id=pid, tier_label=data.tier_label, effective_to=None).first()
    if old: old.effective_to = date.today()
    t = PriceTier(product_id=pid, effective_from=date.today(), **data.dict())
    db.add(t); db.commit(); db.refresh(t)
    return {"id":t.id,"tier_label":t.tier_label,"price_zar":t.price_zar}

# ── Orders ────────────────────────────────────────────────────────────────────
class OrderIn(BaseModel):
    customer_id: int; order_date: str; delivery_address: Optional[str]=None; notes: Optional[str]=None

class OrderItemIn(BaseModel):
    product_id: int; price_tier_id: int; quantity: int

def order_dict(o):
    paid = sum(p.amount_zar for p in o.payments)
    return {
        "id":o.id,"order_number":o.order_number,"customer_id":o.customer_id,
        "customer_name":o.customer.name,"order_date":str(o.order_date),
        "status":o.status,"total_zar":o.total_zar,"paid":paid,"balance":o.total_zar-paid,
        "delivery_address":o.delivery_address,"notes":o.notes,
        "items":[{
            "id":i.id,"product_name":i.product.name,"tier_label":i.price_tier.tier_label,
            "quantity":i.quantity,"unit_price_zar":i.unit_price_zar,"line_total_zar":i.line_total_zar
        } for i in o.items],
        "payments":[{"id":p.id,"amount_zar":p.amount_zar,"payment_date":str(p.payment_date),"method":p.method} for p in o.payments]
    }

@router.get("/orders")
def list_orders(status: Optional[str]=None, db: Session=Depends(get_db), _=Depends(get_current_user)):
    q = db.query(Order)
    if status: q = q.filter(Order.status==status)
    return [order_dict(o) for o in q.order_by(Order.order_date.desc()).all()]

@router.post("/orders")
def create_order(data: OrderIn, db: Session=Depends(get_db), current_user=Depends(get_current_user)):
    count = db.query(Order).count() + 1
    order_number = f"ORD-{date.today().strftime('%Y%m%d')}-{count:03d}"
    o = Order(order_number=order_number, created_by=current_user.id,
              order_date=date.fromisoformat(data.order_date), **data.dict(exclude={"order_date"}))
    db.add(o); db.commit(); db.refresh(o)
    return order_dict(o)

@router.get("/orders/{oid}")
def get_order(oid: int, db: Session=Depends(get_db), _=Depends(get_current_user)):
    o = db.query(Order).get(oid)
    if not o: raise HTTPException(404)
    return order_dict(o)

@router.put("/orders/{oid}/status")
def update_status(oid: int, body: dict, db: Session=Depends(get_db), current_user=Depends(get_current_user)):
    o = db.query(Order).get(oid)
    if not o: raise HTTPException(404)
    new_status = body.get("status")
    valid = {"quote","confirmed","dispatched","delivered","cancelled"}
    if new_status not in valid: raise HTTPException(400, "Invalid status")
    old_status = o.status
    o.status = new_status
    db.commit()
    # GL auto-posting
    db.refresh(o)
    if new_status == "confirmed" and old_status != "confirmed":
        gl.post_order_confirmed(db, o, current_user.id)
    elif new_status == "cancelled" and old_status == "confirmed":
        gl.post_order_cancelled(db, o, current_user.id)
    return order_dict(o)

@router.post("/orders/{oid}/items")
def add_item(oid: int, data: OrderItemIn, db: Session=Depends(get_db), _=Depends(get_current_user)):
    o = db.query(Order).get(oid)
    if not o: raise HTTPException(404)
    tier = db.query(PriceTier).get(data.price_tier_id)
    if not tier: raise HTTPException(404, "Tier not found")
    item = OrderItem(order_id=oid, unit_price_zar=tier.price_zar,
                     line_total_zar=tier.price_zar*data.quantity, **data.dict())
    db.add(item)
    o.total_zar = sum(i.line_total_zar for i in o.items) + item.line_total_zar
    db.commit()
    return order_dict(o)

@router.delete("/orders/{oid}/items/{iid}")
def remove_item(oid: int, iid: int, db: Session=Depends(get_db), _=Depends(get_current_user)):
    item = db.query(OrderItem).filter_by(id=iid, order_id=oid).first()
    if not item: raise HTTPException(404)
    db.delete(item)
    o = db.query(Order).get(oid)
    o.total_zar = sum(i.line_total_zar for i in o.items if i.id != iid)
    db.commit()
    return order_dict(o)

# ── Deliveries ────────────────────────────────────────────────────────────────
class DeliveryIn(BaseModel):
    order_id: int; scheduled_date: str; driver_name: Optional[str]=None; vehicle_reg: Optional[str]=None

@router.get("/deliveries")
def list_deliveries(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return [{"id":d.id,"order_number":d.order.order_number,"customer":d.order.customer.name,
             "scheduled_date":str(d.scheduled_date),"actual_date":str(d.actual_date) if d.actual_date else None,
             "driver_name":d.driver_name,"vehicle_reg":d.vehicle_reg,"status":d.status} for d in db.query(Delivery).all()]

@router.post("/deliveries")
def create_delivery(data: DeliveryIn, db: Session=Depends(get_db), _=Depends(get_current_user)):
    d = Delivery(scheduled_date=date.fromisoformat(data.scheduled_date),
                 order_id=data.order_id, driver_name=data.driver_name, vehicle_reg=data.vehicle_reg)
    db.add(d); db.commit(); db.refresh(d)
    return {"id":d.id,"status":d.status}

@router.put("/deliveries/{did}")
def update_delivery(did: int, body: dict, db: Session=Depends(get_db), _=Depends(get_current_user)):
    d = db.query(Delivery).get(did)
    if not d: raise HTTPException(404)
    for k,v in body.items():
        if hasattr(d,k): setattr(d,k,v)
    db.commit()
    return {"id":d.id,"status":d.status}

@router.get("/deliveries/today")
def today_deliveries(db: Session=Depends(get_db), _=Depends(get_current_user)):
    today = date.today()
    ds = db.query(Delivery).filter_by(scheduled_date=today).all()
    return [{"id":d.id,"order_number":d.order.order_number,"customer":d.order.customer.name,
             "driver_name":d.driver_name,"vehicle_reg":d.vehicle_reg,"status":d.status} for d in ds]

# ── TLB Bookings ──────────────────────────────────────────────────────────────
class TLBIn(BaseModel):
    customer_id: int; booking_date: str; hours_billed: float
    rate_type: str; diesel_included: bool=False; notes: Optional[str]=None

@router.get("/tlb")
def list_tlb(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return [{"id":t.id,"customer":t.customer.name,"booking_date":str(t.booking_date),
             "hours_billed":t.hours_billed,"rate_type":t.rate_type,"diesel_included":t.diesel_included,
             "total_zar":t.total_zar,"status":t.status} for t in db.query(TLBBooking).order_by(TLBBooking.booking_date.desc()).all()]

@router.post("/tlb")
def create_tlb(data: TLBIn, db: Session=Depends(get_db), current_user=Depends(get_current_user)):
    if data.rate_type == "hourly" and data.hours_billed < 3:
        raise HTTPException(400, "Minimum 3 hours for hourly bookings")
    if data.rate_type == "hourly":
        base = data.hours_billed * 1000
    else:
        base = 7500
    total = base + (3000 if data.diesel_included else 0)
    t = TLBBooking(booking_date=date.fromisoformat(data.booking_date), total_zar=total,
                   **data.dict(exclude={"booking_date"}))
    db.add(t); db.commit(); db.refresh(t)
    gl.post_tlb_booking(db, t, current_user.id)
    return {"id":t.id,"total_zar":t.total_zar}

# ── Payments ──────────────────────────────────────────────────────────────────
class PaymentIn(BaseModel):
    order_id: Optional[int]=None; tlb_booking_id: Optional[int]=None
    amount_zar: float; payment_date: str; method: str; reference: Optional[str]=None

@router.post("/payments")
def create_payment(data: PaymentIn, db: Session=Depends(get_db), current_user=Depends(get_current_user)):
    p = Payment(payment_date=date.fromisoformat(data.payment_date), recorded_by=current_user.id, **data.dict(exclude={"payment_date"}))
    db.add(p); db.commit(); db.refresh(p)
    gl.post_payment_received(db, p, current_user.id)
    return {"id":p.id,"amount_zar":p.amount_zar}

@router.get("/payments")
def list_payments(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return [{"id":p.id,"amount_zar":p.amount_zar,"payment_date":str(p.payment_date),"method":p.method,
             "reference":p.reference,"order_id":p.order_id} for p in db.query(Payment).order_by(Payment.payment_date.desc()).all()]

# ── GL ────────────────────────────────────────────────────────────────────────
@router.get("/gl/accounts")
def get_accounts(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return [{"id":a.id,"code":a.code,"name":a.name,"account_type":a.account_type,"normal_balance":a.normal_balance} for a in db.query(Account).order_by(Account.code).all()]

@router.get("/gl/trial-balance")
def trial_balance(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return gl.get_trial_balance(db)

@router.get("/gl/profit-loss")
def profit_loss(start: Optional[str]=None, end: Optional[str]=None, db: Session=Depends(get_db), _=Depends(get_current_user)):
    return gl.get_profit_loss(db, date.fromisoformat(start) if start else None, date.fromisoformat(end) if end else None)

@router.get("/gl/ar-aging")
def ar_aging(db: Session=Depends(get_db), _=Depends(get_current_user)):
    return gl.get_ar_aging(db)

@router.get("/gl/journal")
def journal(db: Session=Depends(get_db), _=Depends(get_current_user)):
    entries = db.query(JournalEntry).order_by(JournalEntry.entry_date.desc()).limit(500).all()
    return [{"id":e.id,"transaction_ref":e.transaction_ref,"entry_date":str(e.entry_date),
             "account_code":e.account.code,"account_name":e.account.name,
             "debit_zar":e.debit_zar,"credit_zar":e.credit_zar,"description":e.description} for e in entries]

class ManualEntryLine(BaseModel):
    account_id: int; debit_zar: float=0; credit_zar: float=0; description: str

class ManualJournalIn(BaseModel):
    entry_date: str; lines: list[ManualEntryLine]

@router.post("/gl/journal")
def post_manual_journal(data: ManualJournalIn, db: Session=Depends(get_db), current_user=Depends(require_admin)):
    total_debit = sum(l.debit_zar for l in data.lines)
    total_credit = sum(l.credit_zar for l in data.lines)
    if abs(total_debit - total_credit) > 0.01:
        raise HTTPException(400, "Debits must equal credits")
    ref = f"MAN-{date.today().strftime('%Y%m%d')}-{db.query(JournalEntry).count()+1}"
    entries = [JournalEntry(transaction_ref=ref, entry_date=date.fromisoformat(data.entry_date),
                            account_id=l.account_id, debit_zar=l.debit_zar, credit_zar=l.credit_zar,
                            description=l.description, source_type="manual", posted_by=current_user.id, is_manual=True)
               for l in data.lines]
    db.add_all(entries); db.commit()
    return {"ref":ref,"entries":len(entries)}

# ── Reports & Export ──────────────────────────────────────────────────────────
@router.get("/reports/summary")
def summary(db: Session=Depends(get_db), _=Depends(get_current_user)):
    total_rev = db.query(func.coalesce(func.sum(Order.total_zar),0)).filter(Order.status!="cancelled").scalar()
    total_paid = db.query(func.coalesce(func.sum(Payment.amount_zar),0)).scalar()
    order_count = db.query(Order).count()
    customer_count = db.query(Customer).count()
    return {"total_revenue":total_rev,"total_paid":total_paid,"outstanding":total_rev-total_paid,
            "order_count":order_count,"customer_count":customer_count}
