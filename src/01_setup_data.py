# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Set up synthetic trade marketing display data
# MAGIC
# MAGIC Creates the schema, a UC volume of synthetic store display photos, and the input tables the
# MAGIC scoring job needs: accounts, surveys, photos, IRIS-style product counts, brand reference data,
# MAGIC Brand x Channel benchmarks, the rubric config, and a manually-labelled evaluation set.
# MAGIC
# MAGIC **All data is synthetic.** Photos are drawn programmatically so the ground truth (price tags,
# MAGIC theme banners, display condition) is known, which lets job 02 measure scoring accuracy.

# COMMAND ----------

dbutils.widgets.text("catalog", "derek_classic_azure_pzga4z")
dbutils.widgets.text("schema", "trade_marketing_display")
dbutils.widgets.text("n_photos", "40")
CATALOG = dbutils.widgets.get("catalog")
SCHEMA = dbutils.widgets.get("schema")
N_PHOTOS = int(dbutils.widgets.get("n_photos"))
FQ = f"{CATALOG}.{SCHEMA}"
VOL = f"/Volumes/{CATALOG}/{SCHEMA}/display_photos"

spark.sql(f"CREATE SCHEMA IF NOT EXISTS {FQ} COMMENT 'Trade marketing display scoring demo (synthetic data)'")
spark.sql(f"CREATE VOLUME IF NOT EXISTS {FQ}.display_photos COMMENT 'Synthetic store display photos'")

# COMMAND ----------

import random, datetime, json, os
from PIL import Image, ImageDraw, ImageFont

random.seed(42)

BRANDS = [
    # brand, type, category, case colour, text colour
    ("Budweiser", "AB", "Premium Lager", (200, 16, 46), (255, 255, 255)),
    ("Bud Light", "AB", "Light Lager", (0, 82, 160), (255, 255, 255)),
    ("Michelob Ultra", "AB", "Light Lager", (235, 235, 240), (10, 40, 110)),
    ("Stella Artois", "AB", "Import", (190, 150, 60), (120, 20, 30)),
    ("Modelo", "COMPETITIVE", "Import", (20, 40, 90), (220, 180, 60)),
    ("Coors Light", "COMPETITIVE", "Light Lager", (150, 190, 220), (20, 20, 20)),
    ("White Claw", "COMPETITIVE", "Seltzer", (250, 250, 250), (30, 30, 30)),
]
CHANNELS = ["Grocery", "Convenience", "Liquor", "Mass"]
REGIONS = ["Midwest", "Southeast", "Northeast", "West"]
CURRENT_THEMES = ["Game Day Ready", "Holiday Cheers", "Hoops Season"]
STALE_THEMES = ["Summer Grilling", "4th of July"]  # out of season in December

def font(size):
    for p in ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()

F_CASE, F_TAG, F_BANNER = font(15), font(20), font(30)

# COMMAND ----------

# Accounts and surveys
accounts = []
for i in range(1, 13):
    ch = CHANNELS[i % len(CHANNELS)]
    accounts.append((f"ACC-{i:04d}", f"{random.choice(['Maple','Riverside','Oak','Union','Harbor','Summit'])} "
                     f"{random.choice(['Market','Foods','Liquors','Stop','Grocers'])} #{100+i}", ch, REGIONS[i % 4]))

def draw_photo(path, brands_on_display, price_tags, theme, theme_state, neat):
    """Draw a synthetic display photo. Returns nothing; ground truth is passed in."""
    W, H = 1024, 768
    img = Image.new("RGB", (W, H), (214, 208, 196))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 560, W, H], fill=(150, 140, 125))          # floor
    d.rectangle([0, 0, W, 60], fill=(240, 240, 235))            # ceiling strip
    # theme banner
    if theme:
        col = (200, 30, 40) if theme_state == "current" else (120, 160, 90)
        d.rectangle([140, 80, 884, 150], fill=col)
        d.text((512, 115), theme.upper(), fill=(255, 255, 255), font=F_BANNER, anchor="mm")
    # stacks of cases, one column group per brand
    x = 60
    for b in brands_on_display:
        name, count = b["brand"], b["count"]
        _, _, _, case_col, txt_col = next(r for r in BRANDS if r[0] == name)
        cols = 2 if count > 6 else 1
        per_col = (count + cols - 1) // cols
        for c in range(cols):
            for r in range(per_col if c < cols - 1 else count - per_col * (cols - 1)):
                jitter = 0 if neat else random.randint(-14, 14)
                cx0 = x + c * 92 + jitter
                cy1 = 555 - r * 58
                d.rectangle([cx0, cy1 - 54, cx0 + 88, cy1], fill=case_col, outline=(40, 40, 40), width=2)
                d.text((cx0 + 44, cy1 - 27), name, fill=txt_col, font=F_CASE, anchor="mm")
        # price tag for this brand
        if name in price_tags:
            tag = price_tags[name]
            tx = x + 6 if tag["attributed"] else x + cols * 92 + 40
            ty = 575
            d.rectangle([tx, ty, tx + 150, ty + 70], fill=(255, 235, 59), outline=(0, 0, 0), width=3)
            label = f"{name.split()[0]} {tag['price']}" if tag["attributed"] else tag["price"]
            d.text((tx + 75, ty + 22), label, fill=(0, 0, 0), font=F_TAG, anchor="mm")
            d.text((tx + 75, ty + 50), tag["pack"], fill=(0, 0, 0), font=F_CASE, anchor="mm")
        x += cols * 92 + 70
    if not neat:  # clutter: empty boxes on the floor
        for _ in range(3):
            fx = random.randint(40, 960)
            d.polygon([(fx, 700), (fx + 60, 690), (fx + 70, 740), (fx + 5, 748)], fill=(170, 130, 80))
    img.save(path, "JPEG", quality=88)

photos, surveys, iris, labels = [], [], [], []
start = datetime.date(2026, 12, 1)
for i in range(1, N_PHOTOS + 1):
    acc = accounts[(i - 1) % len(accounts)]
    sid = f"SRV-{1000 + (i + 1) // 2}"
    if not any(s[0] == sid for s in surveys):
        surveys.append((sid, acc[0], f"REP-{random.randint(100, 160)}", str(start + datetime.timedelta(days=random.randint(0, 14)))))
    pid = f"PH-{i:05d}"
    k = random.choice([1, 2, 2, 3])
    chosen = random.sample(BRANDS, k)
    on_display = [{"brand": b[0], "count": random.choice([3, 4, 5, 6, 8, 10, 12])} for b in chosen]
    price_tags = {}
    for b in on_display:
        r = random.random()
        if r < 0.55:
            price_tags[b["brand"]] = {"price": random.choice(["$17.99", "$19.99", "$22.49", "$15.99"]),
                                      "pack": random.choice(["12-pack", "18-pack", "24-pack"]), "attributed": True}
        elif r < 0.75:
            price_tags[b["brand"]] = {"price": random.choice(["$18.99", "$21.99"]), "pack": "any 12-pack", "attributed": False}
    tr = random.random()
    theme_state = "current" if tr < 0.5 else ("stale" if tr < 0.75 else "none")
    theme = random.choice(CURRENT_THEMES) if theme_state == "current" else (random.choice(STALE_THEMES) if theme_state == "stale" else None)
    neat = random.random() < 0.65
    path = f"{VOL}/{pid}.jpg"
    draw_photo(path, on_display, price_tags, theme, theme_state, neat)
    photos.append((pid, sid, acc[0], path, str(start + datetime.timedelta(days=random.randint(0, 14)))))
    for b in on_display:
        iris.append((pid, b["brand"], b["count"]))
        if b["count"] >= 5:
            t = price_tags.get(b["brand"])
            pricing = 13 if (t and t["attributed"]) else (6 if t else 0)
            themepts = {"current": 11, "stale": 4, "none": 0}[theme_state]
            pres = 7 if neat else 3
            labels.append((pid, b["brand"], pricing, themepts, pres, "synthetic ground truth"))

print(f"{len(photos)} photos, {len(iris)} brand-photo records, {len(labels)} labelled eligible records")

# COMMAND ----------

from pyspark.sql import Row

def save(name, rows, cols, comment):
    df = spark.createDataFrame(rows, cols)
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(f"{FQ}.{name}")
    spark.sql(f"COMMENT ON TABLE {FQ}.{name} IS '{comment}'")

save("accounts", accounts, "account_id string, account_name string, channel string, region string", "Retail accounts (synthetic)")
save("surveys", surveys, "survey_id string, account_id string, rep_id string, survey_date string", "Rep store surveys (synthetic)")
save("photos", photos, "photo_id string, survey_id string, account_id string, file_path string, captured_at string", "Display photos in the UC volume")
save("iris_counts", iris, "photo_id string, brand string, product_count int", "IRIS-style product counts by photo and brand (synthetic)")
save("brands", [(b[0], b[1], b[2]) for b in BRANDS], "brand string, brand_type string, category string", "Brand reference: AB vs competitive")
save("manual_scores", labels, "photo_id string, brand string, pricing_pts int, theme_pts int, presentation_pts int, note string",
     "Manually labelled evaluation set (synthetic ground truth)")

# Brand x Channel benchmark quartiles of product count (would come from the uploaded Excel today)
spark.sql(f"""
CREATE OR REPLACE TABLE {FQ}.brand_channel_benchmarks
COMMENT 'Brand x Channel product-count quartiles used for relative size scoring' AS
SELECT b.brand, a.channel,
       percentile_approx(i.product_count, 0.25) AS q1,
       percentile_approx(i.product_count, 0.50) AS q2,
       percentile_approx(i.product_count, 0.75) AS q3
FROM {FQ}.iris_counts i
JOIN {FQ}.photos p USING (photo_id)
JOIN {FQ}.accounts a USING (account_id)
JOIN {FQ}.brands b USING (brand)
GROUP BY b.brand, a.channel
""")

rubric = [
    ("V6", "pricing", 13, "Shopper-facing price or offer present AND clearly attributed to this brand = 13; price/offer present but generic or not attributable to this brand = 6; none = 0."),
    ("V6", "theme", 11, "Current, in-season program or theme signage linked to the display = 11; stale or out-of-season theme (e.g. summer in December) = 4; no theme = 0."),
    ("V6", "presentation", 7, "Display condition and organization: neat, aligned, no clutter = 7; disorganized, misaligned or cluttered = 3."),
    ("V6", "relative_size", 9, "Deterministic: product count vs Brand x Channel quartiles (>=q3: 9, >=q2: 6, >=q1: 3, else 0)."),
]
save("rubric_config", rubric, "version string, category string, max_points int, guidance string",
     "Display audit rubric config (summarised V6 weights, 40-point core score)")

spark.sql(f"""
CREATE TABLE IF NOT EXISTS {FQ}.score_overrides (
  photo_id STRING, brand STRING, original_total INT, override_total INT,
  reason STRING, reviewer STRING, override_ts TIMESTAMP)
COMMENT 'Reviewer overrides written by the display review app'
""")

display(spark.sql(f"SHOW TABLES IN {FQ}"))
