import pandas as pd
import pytest

from app.listings.clean import clean
from app.listings.parse import parse_post, scrub
from app.listings.telegram import write_rows


def test_scrub_removes_phones_and_handles():
    out = scrub("Call 0911 234 567 or +251 912345678, DM @seller_abebe")
    assert "091" not in out and "251" not in out and "abebe" not in out


def test_excavator_post_in_english():
    r = parse_post("CAT 320D excavator 2014 model, 9,500 hrs, Adama. Price 6.5 million birr. 0911223344",
                   "2026-11-02", "telegram", "t.me/x/1")
    assert (r.family, r.brand, r.year_made, r.hours, r.price_birr, r.region) == \
        ("excavator", "caterpillar", 2014, 9500, 6.5e6, "oromia")


def test_car_post_in_amharic_km_to_hours():
    r = parse_post("Toyota Vitz 2012 መኪና 120,000 km ዋጋ 1.9 ሚሊየን ብር ቦሌ", "2026-10-01", "telegram")
    assert r.family == "car" and r.price_birr == 1.9e6 and r.hours == 3000 and r.region == "addis"


@pytest.mark.parametrize("text", ["Excavator for rent 2018 price 30,000 birr per day",
                                  "Generator 2019 50kva, call for price", "Nice weather in Addis"])
def test_rejects_rent_unpriced_and_noise(text):
    assert parse_post(text, "2026-10-01", "telegram") is None


def test_write_rows_dedupes(tmp_path):
    r = parse_post("JCB backhoe 2016 price 4.2 million birr", "2026-10-01", "telegram", "t.me/x/9")
    out = tmp_path / "l.csv"
    assert write_rows([r], out) == 1 and write_rows([r], out) == 0


def test_clean_reposts_fx_and_new_price():
    raw = pd.DataFrame([
        dict(family="excavator", brand="sany", year_made=2025, hours=500, price_birr=15e6, region="addis",
             condition="good", date_seen="2026-01-10", source="telegram", url_or_note="a"),
        dict(family="excavator", brand="sany", year_made=2025, hours=500, price_birr=15e6, region="addis",
             condition="good", date_seen="2026-01-20", source="telegram", url_or_note="b"),  # repost
        dict(family="excavator", brand="sany", year_made=2018, hours=8000, price_birr=6e6, region="addis",
             condition="average", date_seen="2026-02-05", source="telegram", url_or_note="c"),
        dict(family="excavator", brand="sany", year_made=None, hours=None, price_birr=5e6, region="addis",
             condition="average", date_seen="2026-02-05", source="telegram", url_or_note="d"),  # no year
    ])
    df = clean(raw, {"fx_birr_per_usd": {"2026-01": 150, "2026-02": 155}})
    assert list(df["url_or_note"]) == ["a", "c"]
    assert df["price_usd"].round().tolist() == [100000, round(6e6 / 155)]
    assert df["new_price_basis"].eq("young_listings").all() and df["origin"].eq("cn_in").all()


def test_clean_requires_fx():
    with pytest.raises(ValueError):
        clean(pd.DataFrame(columns=["family", "brand", "year_made", "price_birr", "date_seen", "hours"]), {})


def test_million_is_not_a_mill():
    r = parse_post("Toyota Corolla 2014 price 2.6 million birr", "2026-12-01", "telegram")
    assert r.family == "car"


def test_model_gives_brand():
    r = parse_post("Vitz 2013 for sale 1.75 million birr", "2026-12-01", "telegram")
    assert (r.brand, r.model) == ("toyota", "vitz")
    assert parse_post("Toyota Land Cruiser V8 2015 price 12 million birr", "2026-12-01", "t").model == "land cruiser"


@pytest.mark.parametrize("text,pt", [("BYD Seagull 2025 3.6 million birr", "electric"),
                                     ("Toyota Corolla Cross hybrid 2023 price 6.8 million", "hybrid"),
                                     ("ID.6 2024 ኤሌክትሪክ ዋጋ 5.9 ሚሊየን", "electric"),
                                     ("Hilux 2016 price 13,000,000 birr", "fuel")])
def test_powertrain(text, pt):
    assert parse_post(text, "2026-12-01", "telegram").powertrain == pt


def test_bare_millions_and_houses():
    assert parse_post("2014 vitz | Waga.5.6", "2026-12-01", "telegram").price_birr == 5.6e6
    assert parse_post("G+1 መኖርያ ቤት 250m2 ዋጋ 55ሚሊየን መኪና ፓርኪንግ", "2026-12-01", "telegram") is None


def test_clean_drops_outliers_and_model_sets_brand():
    base = dict(family="car", brand="toyota", model="dolphin", powertrain="electric", year_made=2024, hours=None,
                region="addis", condition="good", date_seen="2026-03-01", source="telegram")
    raw = pd.DataFrame([{**base, "price_birr": 3e6 + i * 1e4, "url_or_note": str(i)} for i in range(12)]
                       + [{**base, "price_birr": 40e6, "url_or_note": "bad"}])
    df = clean(raw, {"fx_birr_per_usd": {"2026-01": 157}})
    assert "bad" not in set(df["url_or_note"]) and df["brand"].eq("byd").all()


@pytest.mark.parametrize("text,model,brand,pt,year", [
    ("Peugeot 2008 GT line model 2019, price 3,200,000 birr", "2008", "peugeot", "fuel", 2019),
    ("JETOUR X70 2024 ዋጋ 6.5 million", "x70", "jetour", "fuel", 2024),
    ("Suzuki Dezire 2018 price 1,900,000 birr", "dzire", "suzuki", "fuel", 2018),
    ("Toyota Model..Vitz 2008 price 1.6 million birr", "vitz", "toyota", "fuel", 2008),
    ("BYD Song Plus DM-i 2024 price 5.2 million birr", "song plus", "byd", "plugin", 2024),
    ("Toyota Yaris Cross Hybird 2023 price 4,000,000 birr", "yaris", "toyota", "hybrid", 2023),
    ("BYD E2 2025 405km range price 3.1 million birr", "e2", "byd", "electric", 2025),
    ("➡️MAKE\xa0 :--TOYOTA\n✔️MODEL :--Highlander Hybrid 2021 price 9.5 million birr", "highlander", "toyota", "hybrid", 2021),
    ("FOR SALE — RANGE ROVER VELAR P400e 2020 total price: 11,800.000 ETB", "velar", "land rover", "plugin", 2020),
    ("BYD Shark 2025 pickup price 7 million birr", "shark", "byd", "plugin", 2025),
])
def test_more_models(text, model, brand, pt, year):
    r = parse_post(text, "2026-01-05", "test")
    assert (r.family, r.model, r.brand, r.powertrain, r.year_made) == ("car", model, brand, pt, year)


def test_brand_new_and_short_names_need_brand():
    assert parse_post("Brand new BYD Seagull 0 km price 2.4 million birr", "2026-01-05", "t").condition == "new"
    assert parse_post("Every car is clean, Toyota price 1.5 million birr", "2026-01-05", "t").model == "unknown"


@pytest.mark.parametrize("text,price", [
    ("Toyota Vitz model 2008 waga 870 shi ( kash 650 shi bank 220.000)", 870_000),
    ("Hyundai i10 2010\nETB 1,800\n[view car]", 1_800_000),
    ("Toyota Corolla 1997 model\nETB 1.1\n", 1_100_000),
    ("Suzuki Dzire 2022 price : 2,400,000 million", 2_400_000),
    ("Toyota Yaris year: 2012 price:  2.500,000", 2_500_000),
    ("Suzuki Alto yeltefe\n price                                 1500000", 1_500_000),
    ("Toyota Vitz fuel : benzine\nprice : 650, 000 birr", 650_000),
])
def test_price_formats(text, price):
    assert parse_post(text, "2026-01-05", "t").price_birr == price


def test_brand_spellings_and_rentals():
    assert parse_post("Mercedes-Benz EQA 2023 price 7 million", "2026-01-05", "t").brand == "mercedes"
    assert parse_post("make----ford model---f-150 year---2017 price 6,500,000 birr", "2026-01-05", "t").model == "f150"
    assert parse_post("Toyota Vitz for wedding, price 1000 birr per day", "2026-01-05", "t") is None


def test_mekina_fill_adds_year_and_km(tmp_path, monkeypatch):
    from app.listings import mekina
    cache = tmp_path / "f.csv"
    cache.write_text("ref,year,km\nt.me/mekinanet/5,2015,80000\nt.me/mekinanet/6,,\n")
    monkeypatch.setattr(mekina, "CACHE", cache)
    raw = pd.DataFrame({"url_or_note": ["t.me/mekinanet/5", "t.me/mekinanet/6", "t.me/x/1"],
                        "year_made": [None, None, 2010], "hours": [None, None, None]})
    out = mekina.fill(raw)
    assert out["year_made"].tolist()[0] == 2015 and pd.isna(out["year_made"][1]) and out["year_made"][2] == 2010
    assert out["hours"][0] == 80000 / 40


@pytest.mark.parametrize(("text", "model", "want"), [
    ("Toyota Land Cruiser V8 VXR 2016 4WD from Dubai price 18M", "land cruiser", ("VXR 4WD", "Dubai / UAE")),
    ("Yaris Cross hybrid full option japan import", "yaris cross", ("Full option", "Japan")),
    ("BYD Song Plus flagship 2024 made in China", "song plus", ("Flagship", "")),
    ("Vitz 2012 code 2 ሀገር ውስጥ ያገለገለ", "vitz", ("", "Used in Ethiopia")),
    ("Hilux GR sport 2023", "hilux", ("GR", "")),
])
def test_options_trim_and_import_country(text, model, want):
    from app.listings.options import parse_options
    assert parse_options(text, model) == want


def test_options_spec_is_not_a_standard_trim():
    from app.listings.options import parse_options
    assert parse_options("transmission.. manual standard.. europe 🇪🇺 engine.. d4d", "hilux") == ("", "Europe")
    assert parse_options("engine rebuilt with new parts imported from europe", "hilux") == ("", "")


@pytest.mark.parametrize(("text", "want"), [
    ("Toyota RAV4 2021 electric seats, ባትሪ አዲስ, price 11,000,000 birr", "fuel"),
    ("Toyota RAV4 2021 full electric 64 kWh price 11,000,000 birr", "electric"),
    ("Toyota RAV4 2021 hybrid electric windows price 11,000,000 birr", "hybrid"),
    ("BYD Seagull 2024 price 2,900,000 birr", "electric"),
])
def test_electric_needs_a_clear_cue_on_fuel_models(text, want):
    r = parse_post(text, "2026-12-01", "t")
    assert r is not None and r.powertrain == want


def test_features_from_post_text():
    from app.listings.features import parse_features
    f = parse_features("RAV4 2022 full option: sunroof, leather seats, push start, 360 camera, android screen")
    assert {"Sunroof", "Leather seats", "Push start / smart key", "360° camera", "Reverse camera", "Touch screen / CarPlay"} <= set(f)
    assert parse_features("Vitz 2004 manual, clean") == []


def test_car_model_beats_baseline_on_synthetic():
    import numpy as np
    import pandas as pd

    from app.listings.car_model import predict, train
    rng = np.random.default_rng(0)
    n = 3000
    d = pd.DataFrame({"family": "car", "brand": "toyota", "model": rng.choice(["vitz", "rav4", "hilux"], n),
                      "age": rng.integers(0, 20, n),
                      "date_seen": pd.Timestamp("2025-01-01") + pd.to_timedelta(rng.integers(0, 700, n), "D")})
    base = d["model"].map({"vitz": 8000, "rav4": 30000, "hilux": 40000})
    d["price_usd_parallel"] = base * 0.93 ** d["age"] * rng.lognormal(0, 0.08, n)
    d["fx_parallel"] = 150.0
    d["price_birr"] = d["price_usd_parallel"] * 150
    for k in ("powertrain", "condition", "trim", "imported_from", "region", "origin", "features"):
        d[k] = ""
    report, bundle = train(d)
    assert report["median_error_pct"] < report["baseline_median_error_pct"]
    p = predict(bundle, {"brand": "toyota", "model": "rav4", "age": 5, "fx_parallel": 150.0})
    assert p["low_birr"] < p["price_birr"] < p["high_birr"]


def test_website_rows_parse_and_dedupe(tmp_path, monkeypatch):
    from app.listings import websites
    from app.listings.parse import parse_post
    r = parse_post(websites._text("2022 Bestune T33", 3400000, fuel="Benzine"), "2026-12-16", "mekina.net", "mekina.net/1")
    assert r and r.brand == "bestune" and r.model == "t33" and r.year_made == 2022 and r.price_birr == 3400000
    out = tmp_path / "raw.csv"
    out.write_text("family,brand,model,powertrain,year_made,hours,price_birr,region,condition,date_seen,source,url_or_note\n"
                   "car,bestune,t33,fuel,2022,,3400000.0,unknown,average,2026-12-10,telegram,t.me/x/1\n")
    monkeypatch.setattr(websites, "OUT", out)
    assert websites.dedupe([r]) == []  # same car posted on Telegram 6 days earlier
    late = parse_post(websites._text("2022 Bestune T33", 3400000), "2027-02-01", "mekina.net", "mekina.net/2")
    assert websites.dedupe([late]) == [late]


def test_zero_shift_and_placeholder_and_not_local():
    import pandas as pd

    from app.listings import clean as C
    rows = []
    for i in range(8):  # a normal channel: Yaris at about 600k
        rows.append(dict(family="car", brand="toyota", model="yaris", powertrain="fuel", year_made=2010, hours=None,
                         price_birr=600_000 + i * 10_000, region="unknown", condition="average", date_seen=f"2020-0{i % 9 + 1}-05",
                         source="telegram", url_or_note=f"t.me/a/{i}"))
    rows.append({**rows[0], "price_birr": 61_000_000, "url_or_note": "t.me/b/1", "date_seen": "2020-03-01"})  # 100x too high
    rows.append({**rows[0], "price_birr": 291_197, "url_or_note": "cargebeya.com/1", "source": "cargebeya.com"})
    out = C.clean(pd.DataFrame(rows), {"fx_birr_per_usd": {"2020-01": 35.0}})
    assert out.attrs["quality"]["zero_shift"] == 1 and out.attrs["quality"]["not_local"] == 1
    cars = pd.DataFrame(rows[:9]).assign(listed_year=2020)
    fixed = C._zero_shift(cars)
    assert fixed.iloc[8] == 610_000 and (fixed.iloc[:8] == cars["price_birr"].iloc[:8]).all()
