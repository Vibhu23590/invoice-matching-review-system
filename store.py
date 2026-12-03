"""One transaction serializes approvals within a reviewer workspace."""

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone

from policy import BUYER, ORDERS, VENDORS, evaluate, minor, norm, rupees


class Store:
    def __init__(self, url="", local_file=".local/desk.sqlite3"):
        self.url = url
        self.local_file = Path(local_file)
        if not url:
            self.local_file.parent.mkdir(parents=True, exist_ok=True)
        blob = "BYTEA" if url else "BLOB"
        with self.connection(write=True) as db:
            db.execute("CREATE TABLE IF NOT EXISTS desk_spaces (id TEXT PRIMARY KEY)")
            db.execute(f"""CREATE TABLE IF NOT EXISTS desk_runs (
                run_id TEXT PRIMARY KEY, space TEXT NOT NULL, created TEXT NOT NULL,
                filename TEXT NOT NULL, digest TEXT NOT NULL, status TEXT NOT NULL,
                invoice TEXT NOT NULL, outcome TEXT NOT NULL, audit TEXT NOT NULL, pdf {blob}
            )""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS desk_history ON desk_runs(space,status,created)"
            )

            db.execute("""CREATE TABLE IF NOT EXISTS desk_po_amendments (
                space TEXT NOT NULL, po TEXT NOT NULL, previous_limit BIGINT NOT NULL,
                new_limit BIGINT NOT NULL, reason TEXT NOT NULL, created TEXT NOT NULL,
                PRIMARY KEY (space, po, new_limit)
            )""")

    @contextmanager
    def connection(self, write=False):
        if self.url:
            import psycopg
            from psycopg.rows import dict_row

            db = psycopg.connect(self.url, row_factory=dict_row, connect_timeout=12)
        else:
            db = sqlite3.connect(self.local_file, timeout=20)
            db.row_factory = sqlite3.Row
        try:
            if write and not self.url:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def query(self, db, sql, args):
        return db.execute(sql.replace("?", "%s") if self.url else sql, args)

    def lock_workspace(self, db, space):
        self.query(
            db,
            "INSERT INTO desk_spaces VALUES (?) ON CONFLICT(id) DO NOTHING",
            (space,),
        )
        if self.url:
            self.query(
                db, "SELECT id FROM desk_spaces WHERE id=? FOR UPDATE", (space,)
            ).fetchone()

    def current_orders(self, db, space):
        rows = self.query(
            db,
            "SELECT po, MAX(new_limit) AS amount FROM desk_po_amendments WHERE space=? GROUP BY po",
            (space,),
        )
        amended_limits = {row["po"]: row["amount"] for row in rows}
        orders = []
        for order in ORDERS:
            limit = amended_limits.get(order["po"])
            if limit is None:
                orders.append(order)
            else:
                orders.append(
                    {
                        **order,
                        "limit_rupees": f"{limit // 100}.{limit % 100:02d}",
                    }
                )
        return orders

    def purchase_orders(self, space):
        with self.connection() as db:
            return self.current_orders(db, space)

    def amendment_history(self, space):
        with self.connection() as db:
            rows = self.query(
                db,
                """SELECT po,previous_limit,new_limit,reason,created FROM desk_po_amendments
                   WHERE space=? ORDER BY created DESC""",
                (space,),
            )
            return [dict(row) for row in rows]

    def amend_order(self, space, po, new_limit_rupees, reason):
        amount = minor(new_limit_rupees.strip())
        reason = reason.strip()
        if amount is None or amount <= 0:
            raise ValueError(
                "Enter a positive INR total with at most two decimal places."
            )
        if not reason:
            raise ValueError("Enter the reason for the PO amendment.")
        with self.connection(write=True) as db:
            self.lock_workspace(db, space)
            orders = self.current_orders(db, space)
            order = next((o for o in orders if o["po"] == norm(po)), None)
            if not order or order["status"] != "Open":
                raise ValueError("Select an open purchase order.")
            previous_limit = minor(order["limit_rupees"])
            if amount <= previous_limit:
                raise ValueError(
                    f"The new PO amount must exceed the current limit of {rupees(previous_limit)}."
                )
            self.query(
                db,
                """INSERT INTO desk_po_amendments
                   (space,po,previous_limit,new_limit,reason,created) VALUES (?,?,?,?,?,?)""",
                (
                    space,
                    order["po"],
                    previous_limit,
                    amount,
                    reason,
                    datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                ),
            )

    def approvals(self, db, space):
        rows = self.query(
            db,
            "SELECT run_id,digest,invoice,outcome FROM desk_runs WHERE space=? AND status='Approved'",
            (space,),
        )
        approvals = []
        for row in rows:
            invoice = json.loads(row["invoice"])
            outcome = json.loads(row["outcome"])
            approvals.append(
                {
                    **invoice,
                    "run_id": row["run_id"],
                    "digest": row["digest"],
                    "amount": minor(invoice["total"]),
                    "approved_po": outcome.get("po") or invoice["po"],
                }
            )
        return approvals

    def save(
        self,
        space,
        run_id,
        name,
        raw,
        pages,
        inv,
        audit,
        error=None,
        stage=lambda label: None,
        on_check=None,
    ):
        digest = hashlib.sha256(raw).hexdigest()
        with self.connection(write=True) as db:
            self.lock_workspace(db, space)
            existing = self.query(
                db,
                "SELECT outcome FROM desk_runs WHERE space=? AND run_id=?",
                (space, run_id),
            ).fetchone()
            if existing:
                return json.loads(existing["outcome"])
            if error:
                result = {
                    "decision": "Processing failed",
                    "reason": error,
                    "next": "Resolve the issue and run the PDF again.",
                    "checks": [],
                    "balance": None,
                    "related": None,
                    "candidates": [],
                    "po": None,
                }
            else:
                stage("Retrieving prior approvals")
                approvals = self.approvals(db, space)
                stage("Checking supplier, invoice, purchase order and balance")
                orders = self.current_orders(db, space)
                result = evaluate(inv, pages, digest, approvals, orders, on_check)
                if result["related"]:
                    original = next(
                        a for a in approvals if a["run_id"] == result["related"]
                    )
                    po = norm(original["approved_po"])
                    cap = minor(
                        next(o["limit_rupees"] for o in orders if o["po"] == po)
                    )
                    used = sum(
                        a["amount"] for a in approvals if norm(a["approved_po"]) == po
                    )
                    result["balance"] = {
                        "PO limit": cap,
                        "Previously approved": used,
                        "Before": cap - used,
                        "Lifetime tolerance": min(cap // 100, 50000),
                        "After": cap - used,
                    }
            stage("Saving decision and audit trail")
            self.query(
                db,
                "INSERT INTO desk_runs VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    space,
                    datetime.now(timezone.utc).isoformat(timespec="microseconds"),
                    name,
                    digest,
                    result["decision"],
                    inv.model_dump_json() if inv else "{}",
                    json.dumps(result),
                    json.dumps(audit),
                    raw if pages else None,
                ),
            )
            return result

    def review(self, space, run_id, decision, note, po=None):
        """Apply a human decision and preserve the original automated assessment."""
        note = note.strip()
        if decision not in ("Approved", "Rejected") or not note:
            raise ValueError("Enter a review note and choose Approve or Reject.")

        with self.connection(write=True) as db:
            self.lock_workspace(db, space)
            row = self.query(
                db,
                "SELECT status,invoice,outcome,digest FROM desk_runs WHERE space=? AND run_id=?",
                (space, run_id),
            ).fetchone()
            if not row or row["status"] != "Needs review":
                raise ValueError(
                    "This run is no longer awaiting review. Refresh the run history."
                )

            original = json.loads(row["outcome"])
            result = {
                **original,
                "decision": decision,
                "reason": f"Manually {decision.lower()}. {note}",
                "next": "Release to the next AP approval step."
                if decision == "Approved"
                else "Close this invoice. Follow up with the supplier if a correction is needed.",
                "review": {
                    "decision": decision,
                    "note": note,
                    "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "original": original,
                },
            }
            if decision == "Approved":
                self.book_reviewed_invoice(db, space, row, po, result)

            self.query(
                db,
                "UPDATE desk_runs SET status=?, outcome=? WHERE space=? AND run_id=?",
                (decision, json.dumps(result), space, run_id),
            )
            return result

    def book_reviewed_invoice(self, db, space, row, po, result):
        invoice = json.loads(row["invoice"])
        amount = minor(invoice["total"])
        vendor = next(
            (
                v
                for v in VENDORS
                if norm(v["name"]) == norm(invoice["vendor"]) and v["approved"] == "yes"
            ),
            None,
        )
        if (
            invoice["document_type"] != "invoice"
            or norm(invoice["buyer"]) != norm(BUYER)
            or not vendor
            or not norm(invoice["number"])
            or not amount
            or invoice["currency"] != "INR"
        ):
            raise ValueError(
                "Approval needs a valid invoice for Meridian Operations, an approved vendor, an invoice number and a positive INR total."
            )

        orders = self.current_orders(db, space)
        order = next((o for o in orders if o["po"] == norm(po)), None)
        if (
            not order
            or order["vendor_id"] != vendor["vendor_id"]
            or order["status"] != "Open"
            or order["currency"] != invoice["currency"]
        ):
            raise ValueError(
                "Select an open purchase order for this vendor and currency."
            )

        approvals = self.approvals(db, space)
        if any(
            a["digest"] == row["digest"]
            or (
                norm(a["vendor"]) == norm(invoice["vendor"])
                and norm(a["number"]) == norm(invoice["number"])
            )
            for a in approvals
        ):
            raise ValueError(
                "An earlier approval already exists for this invoice. Refer to it before booking a corrected invoice."
            )

        cap = minor(order["limit_rupees"])
        used = sum(
            a["amount"] for a in approvals if norm(a["approved_po"]) == order["po"]
        )
        available = cap - used
        tolerance = min(cap // 100, 50000)
        if amount > available + tolerance:
            raise ValueError(
                f"The current PO balance is {rupees(available)} with {rupees(tolerance)} "
                "in lifetime tolerance. Record a procurement-approved increase under Purchase orders or obtain a corrected invoice before approving."
            )
        result["po"] = order["po"]
        result["balance"] = {
            "PO limit": cap,
            "Previously approved": used,
            "Before": available,
            "Lifetime tolerance": tolerance,
            "After": available - amount,
        }

    def overview(self, space):
        with self.connection() as db:
            counts = self.query(
                db,
                "SELECT status, COUNT(*) AS n FROM desk_runs WHERE space=? GROUP BY status",
                (space,),
            )
            return {r["status"]: r["n"] for r in counts}

    def review_queue(self, space):
        with self.connection() as db:
            rows = self.query(
                db,
                """SELECT run_id,filename,invoice,outcome FROM desk_runs
                WHERE space=? AND status='Needs review' ORDER BY created ASC LIMIT 3""",
                (space,),
            )
            return [dict(r) for r in rows]

    def history(self, space):
        with self.connection() as db:
            rows = self.query(
                db,
                """SELECT run_id,created,filename,status,invoice,outcome
                                    FROM desk_runs WHERE space=? ORDER BY created DESC""",
                (space,),
            )
            return [dict(r) for r in rows]

    def detail(self, space, run_id):
        with self.connection() as db:
            r = self.query(
                db,
                "SELECT * FROM desk_runs WHERE space=? AND run_id=?",
                (space, run_id),
            ).fetchone()
            return dict(r) if r else None
