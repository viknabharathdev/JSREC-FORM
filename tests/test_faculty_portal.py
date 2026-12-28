from test_approvals import build_app, decide, seeded, switch, unsigned_seeded  # noqa: F401


def test_faculty_navigation_uses_only_assigned_workspaces(seeded):
    _, client, _, _ = seeded
    assert client.get("/workspace/faculty/classes").status_code == 404
    switch(client, "faculty")
    dashboard = client.get("/workspace/faculty").data
    assert b"Assigned students" in dashboard and b"Class Advisor" in dashboard and b"Mentor" in dashboard
    folders = client.get("/workspace/faculty/classes?view=list").data
    assert b'aria-label="Workspaces"' in folders and b"list-view" in folders
    records = client.get("/workspace/faculty/records").data
    assert records.count(b"Avery Rao") == 1 and b"Reese Kumar" in records
    assert b"Sam Rivera" in client.get("/workspace/faculty/profile").data
    switch(client, "mentor")
    dashboard = client.get("/workspace/faculty").data
    assert b"Mentee groups" in dashboard and b'page=classes' not in dashboard
    assert client.get("/workspace/faculty/classes").status_code == 404
    assert client.get("/workspace/reviews/advisor").status_code == 404
    assert client.get("/workspace/payments/advisor").status_code == 404
    assert b'aria-label="Workspaces"' not in client.get("/workspace/faculty/mentees").data


def test_faculty_inbox_search_and_stage_specific_history(seeded):
    _, client, identifier, _ = seeded
    switch(client, "faculty")
    ref = f"Leave #{identifier}".encode()
    assert ref in client.get("/workspace/reviews/mentor?kind=leave&status=pending&q=DEMO-101").data
    assert ref not in client.get("/workspace/reviews/mentor?kind=od&status=pending").data
    assert ref not in client.get("/workspace/reviews/mentor?status=pending&q=missing").data
    assert decide(client, "mentor", identifier).status_code == 303
    assert ref in client.get("/workspace/reviews/mentor?status=approved").data
    assert ref in client.get("/workspace/reviews/advisor?status=pending").data
    assert decide(client, "advisor", identifier, "reject", "Synthetic reason").status_code == 303
    assert ref in client.get("/workspace/reviews/advisor?status=rejected").data
    assert ref not in client.get("/workspace/reviews/mentor?status=rejected").data
