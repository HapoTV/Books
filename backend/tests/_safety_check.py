import asyncio, os
from datetime import date
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")
db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


async def main():
    today = date.today().isoformat()
    for e in await db.entities.find({}, {"_id": 0, "id": 1, "name": 1, "auto_reminders": 1, "auto_statements": 1, "brand_color": 1}).to_list(50):
        invs = await db.invoices.find({"entity_id": e["id"], "status": {"$in": ["sent", "partial"]}}, {"_id": 0, "contact_id": 1, "due_date": 1, "invoice_number": 1}).to_list(5000)
        real_overdue = 0
        for i in invs:
            c = await db.contacts.find_one({"id": i["contact_id"]}, {"_id": 0, "name": 1, "email": 1})
            if c and c.get("email") and not c["name"].startswith("TEST_") and (i.get("due_date") or "9") < today:
                real_overdue += 1
        print(e["name"], e["id"], e.get("auto_reminders"), e.get("auto_statements"), e.get("brand_color"), "open:", len(invs), "real_overdue_w_email:", real_overdue)
    print("pay_tokens:", await db.pay_tokens.count_documents({}))

asyncio.run(main())
