"""
Dish name matching: our menu names (often misspelt or abbreviated) against Talabat dish names.

Both sides are normalised to the same vocabulary (spelling variants -> one word), then a Talabat
dish scores by how many of our words it contains (fuzzy, so small typos still match) and how few
extra words it adds. Very short names like "Orange" or "Oreo" get a word from their category
("juice", "milkshake") so they find the drink, not the fruit or the biscuit.
"""
import re
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache

# Spelling variants -> one canonical word (both sides go through this)
SYNONYMS = {
    'poratta': 'parotta', 'porotta': 'parotta', 'barotta': 'parotta', 'paratha': 'parotta',
    'parota': 'parotta', 'porata': 'parotta', 'paratta': 'parotta', 'parathas': 'parotta',
    'biriyani': 'biryani', 'briyani': 'biryani', 'biriani': 'biryani', 'beriyani': 'biryani',
    'kuruma': 'kurma', 'korma': 'kurma', 'khorma': 'kurma',
    'zinker': 'zinger', 'zingar': 'zinger',
    'berger': 'burger', 'burgar': 'burger', 'burgers': 'burger',
    'nuggots': 'nuggets', 'nugget': 'nuggets', 'nugets': 'nuggets',
    'omelettte': 'omelette', 'omlette': 'omelette', 'omlet': 'omelette', 'omelet': 'omelette',
    'pappaya': 'papaya', 'papaiya': 'papaya',
    'avacado': 'avocado', 'avacodo': 'avocado',
    'bluberry': 'blueberry',
    'schezwan': 'schezwan', 'szechuan': 'schezwan', 'schezuan': 'schezwan', 'shezwan': 'schezwan',
    'sezwan': 'schezwan', 'szechwan': 'schezwan', 'schezwaan': 'schezwan',
    'gobhi': 'gobi', 'cauliflower': 'gobi',
    'sarbath': 'sarbath', 'sharbat': 'sarbath', 'sarbat': 'sarbath', 'sharbath': 'sarbath',
    'chickoo': 'chikoo', 'chiku': 'chikoo', 'sapota': 'chikoo', 'chikku': 'chikoo',
    'pistachio': 'pista', 'almond': 'badam',
    'kebab': 'kabab', 'kebap': 'kabab', 'kababs': 'kabab', 'kebabs': 'kabab',
    'hammour': 'hamour', 'hamoor': 'hamour',
    'motta': 'matta', 'mota': 'matta',
    'tai': 'thai',
    'chi': 'chicken', 'chkn': 'chicken', 'chick': 'chicken',
    'dbl': 'double', 'w': 'with',
    'fillets': 'fillet', 'filet': 'fillet',
    'prawn': 'prawns', 'shrimp': 'prawns', 'shrimps': 'prawns',
    'noodle': 'noodles',
    'chilly': 'chilli', 'chili': 'chilli',
    'manchoorian': 'manchurian', 'manchuri': 'manchurian',
    'milkshake': 'milkshake', 'shake': 'milkshake', 'shakes': 'milkshake',
    'juices': 'juice', 'mojitos': 'mojito',
    'faluda': 'falooda', 'falooda': 'falooda', 'faloodah': 'falooda',
    'charcol': 'charcoal', 'grilled': 'grill',
    'sandwhich': 'sandwich', 'sandwiches': 'sandwich',
    'mutten': 'mutton', 'lamb': 'mutton',
    'chiken': 'chicken', 'chicken': 'chicken',
    'masaala': 'masala',
    'sp': 'special', 'spl': 'special', 'spcl': 'special',
    'kiwis': 'kiwi', 'grapes': 'grape', 'oranges': 'orange', 'apples': 'apple',
    'strawberries': 'strawberry', 'mangoes': 'mango', 'bananas': 'banana',
    'watermelon': 'watermelon', 'water': 'water',
    'avil': 'avil', 'aval': 'avil',
    'appams': 'appam', 'hoppers': 'appam',
}

# Words that carry no dish meaning (ignored on our side; on Talabat's side they don't count as extra)
STOPWORDS = {
    'normal', 'special', 'the', 'and', 'n', 'with', 'in', 'of', 'a', 'sauce', 'style', 'ind',
    'regular', 'single', 'full', 'half', 'quarter', 'pcs', 'pc', 'piece', 'pieces', 'plate',
    'portion', 'large', 'small', 'medium', 'big', 'new', 'fresh', 'combo', 'meal', 'set',
    'one', 'two', 'served', 'item', 'items',
    'thani',  # Malayalam "pure/authentic" ("Thani Nadan" = proper home style)
}

# A word from the category added to very short names (one or two words), so "Orange" means juice
CATEGORY_HINTS = (
    ('milk shake', 'milkshake'), ('milkshake', 'milkshake'), ('shake', 'milkshake'),
    ('juice', 'juice'), ('mix', 'juice'), ('lassi', 'lassi'), ('mojito', 'mojito'),
    ('falooda', 'falooda'), ('burger', 'burger'), ('club', 'club'), ('sandwich', 'sandwich'),
    ('biriyani', 'biryani'), ('biryani', 'biryani'), ('mandi', 'mandi'), ('fried rice', 'rice'),
    ('fried chicken', 'chicken'), ('bucket', 'chicken'), ('grill', 'grill'), ('bbq', 'charcoal'),
    ('beef', 'beef'), ('mutton', 'mutton'),
)

_WORD_RE = re.compile(r"[a-z0-9]+")


def words(text):
    """Lower-case words with spelling variants folded together (no stopword removal)."""
    out = []
    for w in _WORD_RE.findall((text or '').lower().replace('&', ' and ')):
        out.append(SYNONYMS.get(w, w))
    return out


def normalise(text):
    """Canonical word string stored for every Talabat dish (used for indexing)."""
    return ' '.join(words(text))


def query_words(item, category=''):
    """The words we look for: the item's meaningful words, plus a category word for short names."""
    item = re.sub(r'#\s*\d+', ' ', item or '')   # "Mutton Mandi #1" -> option number, not part of the dish
    core = [w for w in words(item) if w not in STOPWORDS]
    if not core:
        core = words(item)
    if len(core) <= 2:
        cat = (category or '').lower()
        for needle, hint in CATEGORY_HINTS:
            if needle in cat and hint not in core:
                core.append(hint)
                break
    # keep order, drop repeats
    seen, out = set(), []
    for w in core:
        if w not in seen:
            seen.add(w)
            out.append(w)
    return out


@lru_cache(maxsize=200000)
def _pair(q, d):
    """Similarity of two different words (cached: the same pairs come up for every dish)."""
    best = 0.0
    if len(q) >= 4 and len(d) >= 4:
        r = SequenceMatcher(None, q, d).ratio()
        if r >= 0.82:
            best = r
    # "chickenfry" / "kitkat" written together vs apart
    if len(q) >= 5 and len(d) >= 5 and (q in d or d in q) and best < 0.85:
        best = 0.85
    return best


def _word_match(q, dish_words):
    """1.0 for the same word, a partial score for a close spelling, else 0."""
    if q in dish_words:
        return 1.0
    return max((_pair(q, d) for d in dish_words), default=0.0)


def score(query, dish_text):
    """
    0..1. Coverage of our words matters most; extra words on the Talabat side lower the score a
    little (so "Chicken Fried Rice" beats "Chicken Fried Rice with Chilli Chicken Combo").
    The first word (usually the main ingredient or dish) must be present.
    """
    if not query:
        return 0.0
    dish_words = [w for w in dish_text.split() if w]
    if not dish_words:
        return 0.0
    matches = [_word_match(q, dish_words) for q in query]
    if matches[0] == 0.0:
        # Main word missing ("Beef Fry" vs "Chicken Fry"): only tolerated for names of three or
        # more words whose other words all match exactly ("Nadan Chicken Charcoal" -> "Chicken Charcoal")
        if len(query) < 3 or min(matches[1:]) < 1.0:
            return 0.0
    coverage = sum(matches) / len(query)
    if coverage < 0.5:
        return 0.0
    meaningful = [w for w in dish_words if w not in STOPWORDS] or dish_words
    extra = max(0, len(meaningful) - sum(1 for m in matches if m > 0))
    precision = 1.0 / (1.0 + 0.25 * extra)
    return round(0.75 * coverage + 0.25 * precision, 4)


def expand_vocabulary(query, vocabulary):
    """Index words to look up for each query word: itself plus close spellings in the index."""
    keys = set()
    for q in query:
        keys.add(q)
        if len(q) >= 4:
            keys.update(get_close_matches(q, vocabulary, n=4, cutoff=0.82))
    return keys
