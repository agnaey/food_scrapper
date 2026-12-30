# Plate: find photos for dishes that have none

Plate is a small local web app. You give it an Excel list of restaurant dishes that have no photo. It
reads Talabat menus, finds dishes with the same or a similar name, and shows their photos. You click
the right one. Plate saves it to a tidy folder (`food_images/<Restaurant>/<No> - <Item>.jpg`) and
lists everything in an Excel export.

![Restaurant page: photo choices for each dish, labelled with the site they came from](docs/screenshots/restaurant.png)

*Screenshots use made-up demo dishes ("Demo Kitchen", "Sample Cafe").*

## What it does

- **Reads a dish list from Excel.** Each sheet is one restaurant, with the columns `No.`, `Item`,
  `Category`, `Price (AED)` and `Dashboard page`. You can upload the file on the Overview page or
  point Plate at it in `.env`.
- **Reads Talabat menus.** It covers Kerala, South Indian, Indo-Chinese, cafeteria, juice, milkshake,
  burger, fried chicken, mandi, grill and biryani restaurants that deliver to one area of Dubai.
  The first read takes about 10 minutes (around 400 menus and 48,000 dishes). Menus are kept for
  7 days, and "Read new menus" fetches only new or out-of-date ones.
- **Matches names the way people write them**, for example Poratta/Paratha/Parotta,
  Biriyani/Biryani, Kuruma/Korma and Zinker Berger/Zinger Burger. Short names borrow their category,
  so "Orange" in Fresh Juices looks for orange juice, not orange cake.
- **Shows up to 40 photos for each dish** in a grid with no side scrolling: 10 at first, then
  "Show more photos" adds 10 at a time. Close matches are marked.
- **Labels every photo with its source site** ("From Talabat · restaurant name"). The site and
  restaurant are stored with each saved photo and appear in the Excel export.
- **Other tools for each dish:** "Other words" searches again with your own words, "Paste photo link"
  saves any image address, and "Skip" hides house specials that no other menu has.
- **Exports** an Excel list (all restaurants or one) and a zip of the saved photos.

| Overview | Phone |
|---|---|
| ![Overview page](docs/screenshots/overview.png) | ![Phone view](docs/screenshots/phone.png) |

## Run it (Windows)

1. Create a virtual environment one folder above this project (`..\env`) and install the
   requirements:
   ```
   python -m venv ..\env
   ..\env\Scripts\pip install -r requirements.txt
   ```
2. Optionally, create a `.env` file next to `manage.py` (see [Settings](#settings)).
3. Double-click `run_plate.bat`, then open http://127.0.0.1:8001/.
4. On the Overview page, upload your dish workbook. Then click **Read new menus** once.
5. Open a restaurant and click a photo to save it.

## Settings

Put these in `.env` next to `manage.py`. The file is ignored by git. All of them are optional.

| Name | What it does | Default |
|---|---|---|
| `PLATE_WORKBOOK` | Workbook offered by the one-click import | `../missing photos.xlsx` |
| `PLATE_DB` | SQLite database file | `plate.sqlite3` |
| `DJANGO_SECRET_KEY` | Django secret key | generated once into `.secret_key` |
| `DJANGO_DEBUG` | `1` for debug mode | off |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names | `localhost,127.0.0.1` |

`TALABAT_AREA` (the delivery area) and `TALABAT_CUISINES` (each cuisine and how many pages of 15
restaurants to read) are set in `menu_shots/settings.py`.

## Photo sources

| Site | Status |
|---|---|
| **Talabat** | Used. Menus and dish photos are public on the website. |
| Noon | Not used. noon.com did not answer from the test network at all; the Overview page shows a live check. |
| Keeta | Not used. The website lists restaurant names and logos only; menus need the app. |
| Smiles | Not used. The website has marketing pages only, with no menus. |
| Careem | Not used. The website blocks automated readers, and its web ordering page is empty without the app. |

Plate does not try to get around app-only pages or bot checks.

## How it works

```
finder/
  importer.py    reads the Excel dish list (every sheet = one restaurant)
  talabat.py     reads Talabat restaurant lists and menus, paced to avoid "too many requests"
  matching.py    name clean-up, spelling variants and the similarity score
  search.py      word index over all menu dishes, photo choices, safe photo download
  views.py       pages, JSON endpoints, Excel and zip exports
  middleware.py  write requests must come from the app's own pages
  noon.py        live "can Noon be reached" check
```

- Django 4.2 with SQLite and plain JavaScript, no front-end build step.
- Talabat answers "too many requests" after about 200 quick reads, so Plate uses 2 workers with a
  pause between reads, and waits when Talabat asks it to.
- Photos are downloaded only from public addresses (no private or local network), must be real
  images of at least 200 px, and may be at most 20 MB.

## Tests

```
..\env\Scripts\python.exe manage.py test finder
```

The tests cover name matching, import, photo choices, page rendering, the write guard, saving and
refusing photos, and the exports.

## Please note

The photos belong to the restaurants that posted them on Talabat. Check that you may use a photo, or
use it only as a reference for your own shoot, before publishing it anywhere.

Your dish list, the database and the saved photos stay on your computer. `.gitignore` keeps
`*.xlsx`, `*.sqlite3`, `food_images/`, `.env` and logs out of git.
