from collections import Counter


def by_kind(result, kind):
    return {p.title: p for p in result.proposals if p.kind == kind}


def test_every_finding_on_the_snapshot(world):
    result = world.reconcile()
    assert Counter(r["outcome"] for r in result.locations) == {
        "Match": 16, "Outdated details": 9, "Wrong parent": 4, "No CRM account": 4, "Change of ownership": 2,
    }
    assert set(by_kind(result, "create")) == {
        "Amberly Manor", "Bellhaven at Union Square", "Bellhaven of Batavia", "Bellhaven of Carlisle",
    }
    assert set(by_kind(result, "reparent")) == {
        "Bellhaven Crossings of Lima", "Bellhaven Meadows of Findlay", "Bellhaven of Kettering", "Bellhaven of Zanesville",
    }
    assert set(by_kind(result, "chow_create")) == {"Bellhaven of Marietta", "Bellhaven of Tiffin"}
    assert set(by_kind(result, "chow_link")) == {"Bellhaven of Sandusky"}
    assert set(by_kind(result, "needs_review")) == {"Bellhaven of Coldwater", "Bellhaven Care Center of Alliance"}
    assert set(by_kind(result, "duplicate")) == {
        "Bellhaven of Owosso", "Harborview Nursing & Rehab of Port Clinton", "Harborview Shores of Erie",
        "Cedar Trail of Monroe", "Monroe Gardens Care Center", "Kettering Senior Campus", "Kettering Nursing & Rehabilitation",
    }


def test_same_name_in_another_state_is_not_a_match(world):
    proposal = by_kind(world.reconcile(), "create")["Amberly Manor"]
    assert "Colorado Springs, CO" in proposal.ruled_out[0]["why"]


def test_same_town_and_similar_name_on_another_street_is_not_a_match(world):
    proposal = by_kind(world.reconcile(), "create")["Bellhaven at Union Square"]
    assert proposal.ruled_out[0]["name"] == "Union Square Senior Living"


def test_open_ar_under_the_right_parent_needs_no_chow(world):
    subjects = {p.subject for p in world.reconcile().proposals}
    for name in ("Bellhaven Terrace of Akron", "Bellhaven of Defiance", "Bellhaven of Meadville"):
        assert world.account(name)["account_id"] not in subjects


def test_sop_needs_both_revenue_and_open_ar(world):
    lima = world.account("Bellhaven Crossings of Lima")["account_id"]
    for revenue, ar, kind in ((47000, 0, "reparent"), (0, 500, "reparent"), (47000, 500, "chow_create")):
        world.accounts[lima].update(lifetime_revenue=revenue, outstanding_ar=ar)
        assert "Bellhaven Crossings of Lima" in by_kind(world.reconcile(), kind), (revenue, ar)


def test_chow_leaves_the_old_account_alone_except_for_the_link(world):
    for proposal in by_kind(world.reconcile(), "chow_create").values():
        create, link = proposal.writes
        assert create.action == "create"
        assert link.fields == {"chow_current_account": "$new_account"} and not link.note


def test_duplicate_with_open_ar_under_another_parent_is_linked_not_closed(world):
    other = world.account("Harborview Shores of Erie")["account_id"]
    world.accounts[other].update(lifetime_revenue=9000, outstanding_ar=100)
    proposal = by_kind(world.reconcile(), "chow_link")["Harborview Shores of Erie"]
    assert proposal.writes[0].fields == {"chow_current_account": world.account("Bellhaven Shores of Erie")["account_id"]}


def test_duplicate_owosso_keeps_the_account_that_matches_the_website(world):
    proposal = by_kind(world.reconcile(), "duplicate")["Bellhaven of Owosso"]
    assert proposal.subject == "001QU150PM4Z15UA71"
    assert proposal.writes[0].fields["duplicate_of_account"] == "001EGU7BMJ942ZTRE6"
