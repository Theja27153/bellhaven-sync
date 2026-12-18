from crm_sync.crm import CrmError

BELLHAVEN = "0015QAPLGS3FVYEEEM"


def test_nothing_is_written_until_approval(world):
    world.check()
    world.ui.get("/")
    item = world.pending()[0]
    world.ui.get(f"/items/{item['key']}")
    world.post(f"/items/{item['key']}/reject", data={"reason": "not sure"})
    assert len(world.pending()) == 28
    assert world.writes == []


def test_approving_everything_gives_a_clean_crm(world):
    before = {k: dict(v) for k, v in world.accounts.items()}
    world.check()
    world.approve_all()

    accounts = world.crm.accounts()
    live = [a for a in accounts if a["parent_id"] == BELLHAVEN and a["status"] == "Active"
            and not a["duplicate_of_account"] and not a["chow_current_account"]]
    site = {r["location"]["name"]: r["location"] for r in world.store.latest_run()["locations"]}
    assert sorted(a["name"] for a in live) == sorted(site)
    assert all(a["billing_zip"] == site[a["name"]]["zip"] for a in live)

    # old CHOW accounts: only the link changed
    for name, old_id in (("Bellhaven of Marietta", "001A34WFSUYHCRBLFT"), ("Bellhaven of Tiffin", "001U6RW32TY0WSXZZB")):
        new = world.account(name, parent="Bellhaven")
        assert world.accounts[old_id] == {**before[old_id], "chow_current_account": new["account_id"]}
    sandusky = "001SXSF4ELF0Z2LGDM"
    assert world.accounts[sandusky] == {**before[sandusky], "chow_current_account": "0017JP8Z1UQ763BVK3"}

    # everything else is untouched
    touched = {account_id for _, account_id, _ in world.writes}
    assert all(world.accounts[k] == v for k, v in before.items() if k not in touched)
    assert len(accounts) == 121 + 6

    # second run has nothing to propose
    writes = len(world.writes)
    world.check()
    assert world.pending() == [] and len(world.writes) == writes
    stats = world.store.latest_run()["stats"]
    assert stats["matched"] == 35 and stats["new"] == 0


def test_rerun_keeps_one_row_per_finding(world):
    world.check()
    keys = {i["key"] for i in world.pending()}
    world.check()
    assert {i["key"] for i in world.pending()} == keys and len(keys) == 29


def test_rejected_items_do_not_come_back(world):
    world.check()
    for item in world.pending():
        world.post(f"/items/{item['key']}/reject")
    world.check()
    assert world.pending() == []


def test_rejected_rename_is_not_added_to_a_later_fix(world):
    world.check()
    item = world.find("update", "The Arbors at Bellhaven - Dayton")
    world.post(f"/items/{item['key']}/reject")
    world.accounts[item["subject"]]["billing_zip"] = "99999"
    world.check()
    again = world.find("update", "The Arbors at Bellhaven - Dayton")
    assert again["writes"][0]["fields"] == {"billing_zip": "45406"}


def test_rejected_new_account_stays_rejected_when_the_phone_changes(world):
    world.check()
    item = world.find("create", "Bellhaven of Batavia")
    world.post(f"/items/{item['key']}/reject")
    result = world.reconcile()
    proposal = next(p for p in result.proposals if p.title == "Bellhaven of Batavia")
    proposal.writes[0].fields["phone"] = "(555) 000-0000"
    assert proposal.key == item["key"]


def test_reopen_puts_a_rejected_item_back(world):
    world.check()
    key = world.pending()[0]["key"]
    world.post(f"/items/{key}/reject")
    world.post(f"/items/{key}/reopen")
    assert key in {i["key"] for i in world.pending()}
    world.check()
    assert key in {i["key"] for i in world.pending()}


def test_stale_proposal_is_not_written(world):
    world.check()
    item = world.find("reparent", "Bellhaven Crossings of Lima")
    world.accounts[item["subject"]]["outstanding_ar"] = 700
    world.approve(item)
    assert world.writes == []
    assert "changed in the CRM" in world.store.item(item["key"])["error"]
    world.check()
    assert world.find("chow_create", "Bellhaven Crossings of Lima")


def test_duplicate_waits_for_its_surviving_account(world):
    world.check()
    duplicate = world.find("duplicate", "Kettering Senior Campus")
    world.approve(duplicate)
    assert world.writes == []
    assert "first" in world.store.item(duplicate["key"])["error"]
    world.approve(world.find("reparent", "Bellhaven of Kettering"))
    world.approve(duplicate)
    assert world.store.item(duplicate["key"])["status"] == "applied"


def test_half_finished_chow_resumes_without_a_second_account(world, monkeypatch):
    world.check()
    item = world.find("chow_create", "Bellhaven of Tiffin")

    def outage(*_):
        raise CrmError("Simulated outage")

    with monkeypatch.context() as patch:
        patch.setattr(world.crm, "update_account", outage)
        world.approve(item)
    assert [w[0] for w in world.writes] == ["POST"]
    assert world.store.item(item["key"])["status"] == "pending"

    world.approve(item)
    assert [w[0] for w in world.writes] == ["POST", "PATCH"]
    assert world.store.item(item["key"])["status"] == "applied"


def test_create_adopts_an_account_whose_response_was_lost(world):
    world.check()
    item = world.find("create", "Bellhaven of Batavia")
    world.crm.create_account(item["writes"][0]["fields"])  # got through, but the answer never arrived
    world.approve(item)
    assert [w[0] for w in world.writes] == ["POST"]
    assert world.store.item(item["key"])["status"] == "applied"


def test_double_click_writes_once(world):
    world.check()
    item = world.find("create", "Bellhaven of Batavia")
    world.approve(item)
    world.approve(item)
    assert len(world.writes) == 1


def test_other_websites_cannot_approve(world):
    world.check()
    key = world.pending()[0]["key"]
    path = f"/items/{key}/approve"
    response = world.ui.post(path, data={"form_token": world.form_token(path)}, headers={"origin": "https://evil.example"})
    assert response.status_code == 403 and world.writes == []


def test_partial_approval_survives_rerun_and_cannot_be_rejected(world, monkeypatch):
    world.check()
    item = world.find("chow_create", "Bellhaven of Tiffin")

    def outage(*_):
        raise CrmError("Simulated outage")

    with monkeypatch.context() as patch:
        patch.setattr(world.crm, "update_account", outage)
        world.approve(item)
    assert len(world.writes) == 1
    world.post(f"/items/{item['key']}/reject")
    assert world.store.item(item['key'])["status"] == "pending"
    world.check()
    assert world.store.item(item['key'])["status"] == "pending"
    world.approve(item)
    assert [w[0] for w in world.writes] == ["POST", "PATCH"]
    assert world.store.item(item['key'])["status"] == "applied"


def test_browser_write_requires_token_and_same_origin(world):
    world.check()
    path = f"/items/{world.pending()[0]['key']}/approve"
    token = world.form_token(path)
    for data, headers in (
        ({}, {}),
        ({"form_token": "wrong"}, {}),
        ({"form_token": token}, {"sec-fetch-site": "cross-site"}),
        ({"form_token": token}, {"origin": "null"}),
        ({"form_token": token}, {"host": "attacker.example"}),
    ):
        response = world.ui.post(path, data=data, headers=headers)
        assert response.status_code in (400, 403)
        assert world.writes == []
    response = world.ui.post(path, data={"form_token": token}, headers={"origin": "http://127.0.0.1", "sec-fetch-site": "same-origin"})
    assert response.status_code == 200
    assert world.writes
