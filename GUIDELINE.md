# Product Scraper (JSON & CSV) — Guideline

`product_scraper_csv.py` যেকোনো WooCommerce সাইটের listing page (category, brand, shop) থেকে শুরু করে pagination ঘুরে সব product-এর তথ্য সংগ্রহ করে `data/download/` ফোল্ডারে **random unique file name** সহ **JSON** (যেটা `data/exmples/product-example.json` ফরম্যাটের মতো) অথবা **CSV** (বা দুটোই) আকারে সেভ করে।

---

## 1. কী কী লাগবে

- Python 3.8 বা তার উপরে (`python3 --version` দিয়ে দেখো)
- Internet connection
- দুটো library (`requirements.txt` এ দেওয়া আছে): `requests`, `beautifulsoup4`

## 2. Setup (একবারই করতে হবে)

### সহজ উপায় (`run.sh` দিয়ে):
```bash
chmod +x run.sh
./run.sh 1
```

### অথবা নিজে manually করলে:
```bash
python3 -m venv venv
source venv/bin/activate        # Mac / Linux
# venv\Scripts\activate         # Windows

pip install -r requirements.txt
```

---

## 3. Root `config.json` সেট করা

প্রজেক্টের root ফোল্ডারে থাকা [`config.json`](config.json) ফাইলে তোমার URL, কত পেজ নেবে আর কোন ফরম্যাট চাও তা লিখে রাখো:

```json
{
  "url": "https://chocolateshopbd.com/product-category/chocolate/amul/",
  "pages": "1",
  "format": "json",
  "delay": 1.0,
  "output_dir": "data/download",
  "include_source_meta": false
}
```

### `config.json` options:

| Field | কী কাজ করে | উদাহরণ |
|---|---|---|
| `url` | যে category / brand / shop পেজ থেকে download করবে | `"https://.../amul/"` |
| `pages` | কত পেজ download করবে | `"1"` (শুধু ১ম পেজ), `"all"` (সব পেজ), `"3"` (প্রথম ৩ পেজ), `"2-5"` (২ থেকে ৫ নম্বর পেজ) |
| `format` | আউটপুট ফাইল ফরম্যাট | `"json"`, `"csv"`, অথবা `"both"` |
| `delay` | প্রতি request এর মাঝে বিরতি (সেকেন্ড) | `1.0` |
| `output_dir` | ফাইল কোথায় সেভ হবে | `"data/download"` |
| `include_source_meta` | `true` করলে JSON-এ `category`, `image_url`, `product_url` যোগ হবে; `false` রাখলে হুবহু `product-example.json` এর সব key থাকবে | `false` |

---

## 4. Run করার নিয়ম

### `config.json` অনুযায়ী সরাসরি auto download:
```bash
./run.sh
```
অথবা সরাসরি Python দিয়ে:
```bash
python product_scraper_csv.py
```

### ১ পেজ quick test করতে:
```bash
./run.sh 3
```

### Command line থেকে সাময়িকভাবে override করতে চাইলে:
```bash
# সব পেজ JSON হিসেবে
python product_scraper_csv.py "https://chocolateshopbd.com/product-category/chocolate/amul/" --pages all --format json

# প্রথম ৩ পেজ CSV হিসেবে
python product_scraper_csv.py "https://chocolateshopbd.com/product-category/chocolate/amul/" --pages 3 --format csv

# ২ থেকে ৪ পেজ JSON ও CSV দুটোই
python product_scraper_csv.py "https://chocolateshopbd.com/product-category/chocolate/amul/" --pages 2-4 --format both
```

---

## 5. Output ফাইল কোথায় আর কীভাবে তৈরি হয়

- সব ফাইল `data/download/` ফোল্ডারে সেভ হয়।
- প্রতিবার চালালে ফাইলের নাম **random unique ID** সহ তৈরি হয় (যেমন `amul_20261208_124500_a3f9c1.json` / `.csv`), তাই আগের কোনো ফাইল overwrite হবে না।
- মাঝপথে `Ctrl+C` দিয়ে থামালেও ততক্ষণ পর্যন্ত পাওয়া সব product ফাইলটিতে সেভ হয়ে যাবে।
- JSON ফাইলের প্রতিটি item [`data/exmples/product-example.json`](data/exmples/product-example.json)-এর structure অনুযায়ী তৈরি হয় (`title`, `price`, `discounted_price`, `brand`, `short_description`, `description`, `features`, `questions`, `stock_quantity`, `sku`, `weight`, `made_in`, `tags`, `colors`, ইত্যাদি)।
- CSV ফাইল `utf-8-sig` encoding-এ সেভ হয়, তাই Excel এ double-click করে খুললে বাংলা ও `৳` চিহ্ন ঠিকমতো দেখাবে।

---

## 6. সমস্যা হলে কী করবে

| সমস্যা | সমাধান |
|---|---|
| `No product links found on that page.` | Link টা ঠিক listing page কিনা দেখো (single product পেজ দিলে হবে না) |
| `403` / blocked বা `429` | `config.json` এ `"delay": 2.5` বা `3.0` বাড়িয়ে দাও |
| `ModuleNotFoundError` | `./run.sh 1` দিয়ে virtual environment আর library আবার install করো |
| কোনো field খালি আসছে | ওই সাইটের HTML theme class আলাদা হতে পারে; একটা product পেজের HTML দিলে selector adjust করা যাবে |
| Excel এ বাংলা ভাঙা দেখাচ্ছে | CSV সরাসরি Excel এ double-click করে খোলো, "Import as text" দিয়ে নয় |
