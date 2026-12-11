"""Check the CRM end state after review.

1. Every approved change is really in the CRM.
2. A fresh run of the matcher would queue nothing new (everything is either fixed or decided).

    python verify.py
"""
import crm
import matcher
import scraper
import store


def check(ok, msg):
    print(("PASS  " if ok else "FAIL  ") + msg)
    return ok


def verify_decision(d, by_id):
    p, r = d, d["result"]
    title = f"[{p['type']}] {p['title']}"

    if p["type"] == "CREATE":
        new = by_id.get(r.get("created"))
        return check(bool(new) and new["parent_id"] == p["create"]["parent_id"],
                     f"{title}: created {r.get('created')} under Bellhaven")

    if p["type"] == "CHOW":
        old, new = by_id.get(p["account_id"]), by_id.get(r.get("new_account_id"))
        untouched = old and all(old[k] == p["crm_before"][k] for k in
                                ("name", "parent_id", "status", "billing_street", "note"))
        return check(bool(new) and new["parent_id"] == p["create"]["parent_id"]
                     and old["chow_current_account"] == new["account_id"] and untouched,
                     f"{title}: new {r.get('new_account_id')} under Bellhaven, old linked and otherwise unchanged")

    acct = by_id.get(p["account_id"])
    wanted = {k: v for k, v in p["changes"].items() if k != "note"}
    landed = acct and all(acct[k] == v for k, v in wanted.items())
    return check(bool(landed), f"{title}: {wanted}")


def main():
    accounts = crm.get_all_accounts()
    by_id = {a["account_id"]: a for a in accounts}

    print("== Approved changes ==")
    approved = [d for d in store.decided() if d["decision"] == "approved"]
    results = [verify_decision(d, by_id) for d in approved]
    print(f"{sum(results)}/{len(results)} approved changes found in the CRM")

    print("\n== Re-run check ==")
    locations = scraper.scrape()
    proposals, confident = matcher.build_proposals(locations, accounts, crm.get_all_contacts())
    decided_keys = {d["key"] for d in store.decided()}
    new = [p for p in proposals if p["key"] not in decided_keys]
    check(not new, f"a re-run would queue {len(new)} new proposals")
    for p in new:
        print(f"      new: [{p['type']}] {p['title']}")
    print(f"      confident matches: {len(confident)} of {len(locations)} website locations")

    rejected = [d for d in store.decided() if d["decision"] == "rejected"]
    if rejected:
        print(f"\n{len(rejected)} rejected proposal(s) stay rejected and are not re-queued:")
        for d in rejected:
            print(f"      [{d['type']}] {d['title']}")


if __name__ == "__main__":
    main()
