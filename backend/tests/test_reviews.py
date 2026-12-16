def test_register_review_anonymous_and_privacy(client):
    r = client.post("/api/cars/register", json={"phone": "0911 234 567", "nickname": "Abebe"})
    assert r.status_code == 200
    tok = {"Authorization": "Bearer " + r.json()["token"]}
    assert client.post("/api/cars/register", json={"phone": "12345", "nickname": "X y"}).status_code == 422

    w = client.post("/api/cars/reviews", headers=tok, json={
        "model": "vitz", "stars": 4, "fuel": 5, "comment": "Cheap to run. Call me 0911234567", "anonymous": True})
    assert w.status_code == 200 and w.json()["name"] == "Anonymous"
    assert "0911234567" not in w.json()["comment"]
    # writing again updates, never duplicates
    client.post("/api/cars/reviews", headers=tok, json={"model": "vitz", "stars": 5})
    got = client.get("/api/cars/reviews", params={"model": "vitz"}).json()
    assert got["summary"]["count"] == 1 and got["summary"]["avg"] == 5
    assert client.get("/api/cars/ratings").json()["vitz"] == {"avg": 5.0, "count": 1}

    # same phone in another format signs back into the same account; old token stops working
    r2 = client.post("/api/cars/register", json={"phone": "+251 911-234-567", "nickname": "Abebe K"})
    tok2 = {"Authorization": "Bearer " + r2.json()["token"]}
    assert client.get("/api/cars/me", headers=tok).status_code == 401
    rid = client.get("/api/cars/reviews", params={"model": "vitz"}, headers=tok2).json()["reviews"][0]
    assert rid["mine"] is True
    assert client.post("/api/cars/reviews", json={"model": "vitz", "stars": 3}).status_code == 401
    assert client.delete(f"/api/cars/reviews/{rid['id']}", headers=tok2).status_code == 200


def test_phone_not_stored(client):
    client.post("/api/cars/register", json={"phone": "0922000111", "nickname": "Sara"})
    from app.db import SessionLocal
    from app.reviews import CarUser
    with SessionLocal() as db:
        u = db.query(CarUser).one()
        assert "922000111" not in u.phone_hash and len(u.phone_hash) == 64
