"""Turn a free-text sale post (Telegram channel, CSV note) into one price row.

Keeps only what valuation needs: item, year, usage, price, date, region. Phone numbers, @handles
and names are dropped before anything is stored. Every value is an ASKING price, never a sale price.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass

# Order matters: the first family whose keyword appears wins.
FAMILY_WORDS = {
    "excavator": ["excavator", "ኤክስካቫተር", "ስካቫተር"],
    "backhoe": ["backhoe", "back hoe", "jcb 3cx", "ባክሆ"],
    "loader": ["loader", "ሎደር"],
    "grader": ["grader", "ግሬደር"],
    "tractor": ["tractor", "ትራክተር"],
    "generator": ["generator", "genset", "ጀነሬተር"],
    "mill": ["mill", "ወፍጮ"],
    "truck": ["truck", "isuzu fsr", "sino truck", "sinotruk", "dump", "ገልባጭ", "ትራክ"],
    "car": ["car for sale", "መኪና", "sedan", "hatchback", "pickup", "pick up", "suv"],
}
BRANDS = [
    "caterpillar",
    "cat",
    "komatsu",
    "hitachi",
    "volvo",
    "jcb",
    "doosan",
    "hyundai",
    "sany",
    "xcmg",
    "liugong",
    "john deere",
    "new holland",
    "massey ferguson",
    "isuzu",
    "sinotruk",
    "toyota",
    "suzuki",
    "kia",
    "nissan",
    "volkswagen",
    "byd",
    "perkins",
    "cummins",
]

# Model -> brand, so a post that only says "Vitz" still gets its brand. Longest names first when matching.
MODELS = {
    # Toyota
    "land cruiser": "toyota",
    "landcruiser": "toyota",
    "prado": "toyota",
    "corolla cross": "toyota",
    "corolla": "toyota",
    "corola": "toyota",
    "vitz": "toyota",
    "yaris": "toyota",
    "rav4": "toyota",
    "rav 4": "toyota",
    "hilux": "toyota",
    "revo": "toyota",
    "vigo": "toyota",
    "camry": "toyota",
    "belta": "toyota",
    "fortuner": "toyota",
    "hiace": "toyota",
    "haice": "toyota",
    "c-hr": "toyota",
    "chr": "toyota",
    "ch-r": "toyota",
    "ipsum": "toyota",
    "avanza": "toyota",
    "rush": "toyota",
    "platz": "toyota",
    "raize": "toyota",
    "carina": "toyota",
    "tacoma": "toyota",
    "highlander": "toyota",
    "bz3x": "toyota",
    "bz3": "toyota",
    "bz4x": "toyota",
    "starlet": "toyota",
    "passo": "toyota",
    "probox": "toyota",
    "noah": "toyota",
    "voxy": "toyota",
    "coaster": "toyota",
    "4runner": "toyota",
    "prius": "toyota",
    "aqua": "toyota",
    "crown": "toyota",
    "mark x": "toyota",
    "premio": "toyota",
    "allion": "toyota",
    "auris": "toyota",
    # Suzuki
    "dzire": "suzuki",
    "desire": "suzuki",
    "dezire": "suzuki",
    "dzier": "suzuki",
    "dizayer": "suzuki",
    "swift": "suzuki",
    "alto": "suzuki",
    "celerio": "suzuki",
    "grand vitara": "suzuki",
    "vitara": "suzuki",
    "ertiga": "suzuki",
    "spresso": "suzuki",
    "s-presso": "suzuki",
    "every": "suzuki",
    "eeco": "suzuki",
    "baleno": "suzuki",
    "jimny": "suzuki",
    "ciaz": "suzuki",
    "wagon r": "suzuki",
    "xl7": "suzuki",
    "fronx": "suzuki",
    # Hyundai / Kia
    "atos": "hyundai",
    "atoz": "hyundai",
    "i10": "hyundai",
    "i20": "hyundai",
    "accent": "hyundai",
    "elantra": "hyundai",
    "avante": "hyundai",
    "tucson": "hyundai",
    "santa fe": "hyundai",
    "creta": "hyundai",
    "ioniq": "hyundai",
    "getz": "hyundai",
    "starex": "hyundai",
    "staria": "hyundai",
    "kona": "hyundai",
    "bayon": "hyundai",
    "venue": "hyundai",
    "sonata": "hyundai",
    "h1": "hyundai",
    "h-1": "hyundai",
    "verna": "hyundai",
    "picanto": "kia",
    "rio": "kia",
    "sportage": "kia",
    "sorento": "kia",
    "cerato": "kia",
    "seltos": "kia",
    "k5": "kia",
    "soul": "kia",
    "carens": "kia",
    "stonic": "kia",
    "ev6": "kia",
    # Nissan / Mitsubishi / Honda / Mazda / Daihatsu / Isuzu
    "x-trail": "nissan",
    "xtrail": "nissan",
    "navara": "nissan",
    "sunny": "nissan",
    "patrol": "nissan",
    "almera": "nissan",
    "juke": "nissan",
    "qashqai": "nissan",
    "note": "nissan",
    "tiida": "nissan",
    "leaf": "nissan",
    "urvan": "nissan",
    "attrage": "mitsubishi",
    "l200": "mitsubishi",
    "pajero": "mitsubishi",
    "lancer": "mitsubishi",
    "outlander": "mitsubishi",
    "mirage": "mitsubishi",
    "triton": "mitsubishi",
    "asx": "mitsubishi",
    "crv": "honda",
    "cr-v": "honda",
    "civic": "honda",
    "accord": "honda",
    "fit": "honda",
    "hr-v": "honda",
    "jazz": "honda",
    "cx-5": "mazda",
    "mazda3": "mazda",
    "bt-50": "mazda",
    "terios": "daihatsu",
    "d-max": "isuzu",
    "dmax": "isuzu",
    "fsr": "isuzu",
    "npr": "isuzu",
    "nkr": "isuzu",
    # BYD
    "seagull": "byd",
    "seagul": "byd",
    "dolphin": "byd",
    "atto 3": "byd",
    "song plus": "byd",
    "song pro": "byd",
    "song l": "byd",
    "song": "byd",
    "yuan plus": "byd",
    "yuan up": "byd",
    "yuanup": "byd",
    "yuan pro": "byd",
    "yuan": "byd",
    "han": "byd",
    "qin plus": "byd",
    "qin l": "byd",
    "qin": "byd",
    "tang": "byd",
    "leopard": "byd",
    "sealion": "byd",
    "seal": "byd",
    "e2": "byd",
    "e3": "byd",
    "e5": "byd",
    "e6": "byd",
    "e7": "byd",
    "destroyer 05": "byd",
    "chazor": "byd",
    "atto 2": "byd",
    # Other Chinese
    "x70": "jetour",
    "x50": "jetour",
    "x90": "jetour",
    "dashing": "jetour",
    "traveller": "jetour",
    "t2": "jetour",
    "tiggo": "chery",
    "tigoo": "chery",
    "arrizo": "chery",
    "qq": "chery",
    "eado": "changan",
    "cs35": "changan",
    "cs55": "changan",
    "cs75": "changan",
    "uni-t": "changan",
    "uni-k": "changan",
    "eq5": "changan",
    "e-star": "changan",
    "estar": "changan",
    "benni": "changan",
    "nevo": "changan",
    "lumin": "changan",
    "q05": "changan",
    "nevo q05": "changan",
    "qiyuan q05": "changan",
    "a05": "changan",
    "a06": "changan",
    "a07": "changan",
    "e07": "changan",
    "uni-v": "changan",
    "ben ben": "changan",
    "benben": "changan",
    "nammi": "dongfeng",
    "glory": "dongfeng",
    "box": "dongfeng",
    "coolray": "geely",
    "emgrand": "geely",
    "geometry": "geely",
    "saba": "geely",
    "panda": "geely",
    "galaxy": "geely",
    "t77": "bestune",
    "t33": "bestune",
    "t55": "bestune",
    "nat": "bestune",
    "neta v": "neta",
    "neta u": "neta",
    "neta aya": "neta",
    "neta x": "neta",
    "mitra": "wuling",
    "yangguang": "wuling",
    "xingguang": "wuling",
    "bingo": "wuling",
    "air ev": "wuling",
    "hongguang": "wuling",
    "aion": "gac",
    "zs": "mg",
    "mg4": "mg",
    "mg5": "mg",
    "h6": "haval",
    "jolion": "haval",
    "j3": "jac",
    "j7": "jac",
    "520": "lifan",
    "620": "lifan",
    "k60": "karry",
    "x-pv": "dfsk",
    "glory 580": "dfsk",
    # European / US
    "id.3": "volkswagen",
    "id3": "volkswagen",
    "id.4": "volkswagen",
    "id4": "volkswagen",
    "id.6": "volkswagen",
    "id6": "volkswagen",
    "id.5": "volkswagen",
    "golf": "volkswagen",
    "beetle": "volkswagen",
    "passat": "volkswagen",
    "polo": "volkswagen",
    "tiguan": "volkswagen",
    "touareg": "volkswagen",
    "jetta": "volkswagen",
    "lavida": "volkswagen",
    "c180": "mercedes",
    "c200": "mercedes",
    "e200": "mercedes",
    "c-class": "mercedes",
    "e-class": "mercedes",
    "sprinter": "mercedes",
    "2008": "peugeot",
    "3008": "peugeot",
    "5008": "peugeot",
    "206": "peugeot",
    "207": "peugeot",
    "301": "peugeot",
    "308": "peugeot",
    "406": "peugeot",
    "407": "peugeot",
    "508": "peugeot",
    "partner": "peugeot",
    "kangoo": "renault",
    "duster": "renault",
    "logan": "renault",
    "clio": "renault",
    "megane": "renault",
    "discovery": "land rover",
    "velar": "land rover",
    "evoque": "land rover",
    "defender": "land rover",
    "uno": "fiat",
    "ranger": "ford",
    "everest": "ford",
    "fiesta": "ford",
    "focus": "ford",
    "ecosport": "ford",
    "explorer": "ford",
    "ix35": "hyundai",
    "palisade": "hyundai",
    "veloster": "hyundai",
    "pride": "kia",
    "captiva": "chevrolet",
    "ariya": "nissan",
    "e-tron": "audi",
    "eqe": "mercedes",
    "f150": "ford",
    "f-150": "ford",
    "trooper": "isuzu",
    "t3": "volkswagen",
    "liana": "suzuki",
    "frontlander": "toyota",
    "l7": "lifan",
    "j4": "jac",
    "vits": "toyota",
    "vitiz": "toyota",
    "hailux": "toyota",
    "landcruser": "toyota",
    "rav-4": "toyota",
    "swfit": "suzuki",
    "dyzire": "suzuki",
    "speresso": "suzuki",
    "celario": "suzuki",
    "santafee": "hyundai",
    "santa-fe": "hyundai",
    "avanti": "hyundai",
    "terious": "daihatsu",
    "lacer": "mitsubishi",
    "seguel": "byd",
    "cealion": "byd",
    "sea-line": "byd",
    "sea lion": "byd",
    "leopared": "byd",
    "qinplus": "byd",
    "raiz": "toyota",
    "riaze": "toyota",
    "paltz": "toyota",
    "coroll": "toyota",
    "bz4": "toyota",
    "tiago": "chery",
    "thiago": "chery",
    "dolfine": "byd",
    "dolphine": "byd",
    "dolfin": "byd",
    "shark": "byd",
    "sea lion 06": "byd",
    "sealion 06": "byd",
    "sealion 05": "byd",
    "sealion 07": "byd",
    "sea lion 07": "byd",
    "sea lion 05": "byd",
    "tang l": "byd",
    "rava 4": "toyota",
    "santafe": "hyundai",
    "ix 45": "hyundai",
    "ix45": "hyundai",
    "a5": "audi",
    "a4": "audi",
    "a6": "audi",
    "q5": "audi",
    "q7": "audi",
    "ev5": "kia",
    "ev9": "kia",
    "velite 6": "buick",
    "e star": "changan",
    "iveco": "iveco",
    "cobra": "toyota",
    "hongqi e-qm5": "hongqi",
    "e-hs9": "hongqi",
    "h5": "hongqi",
    "001": "zeekr",
    "x": "zeekr",
    "c11": "leapmotor",
    "t03": "leapmotor",
    "c10": "leapmotor",
    "g6": "xpeng",
    "p7": "xpeng",
    "es6": "nio",
    "m5": "aito",
    "m7": "aito",
    "s07": "deepal",
    "l07": "deepal",
    "avatr 11": "avatr",
    "free": "voyah",
    "jaecoo 7": "jaecoo",
    "omoda 5": "omoda",
    "c5": "omoda",
    "tank 300": "great wall",
    "poer": "great wall",
    "wingle": "great wall",
    "ora": "great wall",
    "good cat": "great wall",
    "tunland": "foton",
    "view": "foton",
    "x3 pro": "kaiyi",
    "beijing x7": "baic",
    "seres 3": "seres",
    "skywell": "skywell",
    "t60": "maxus",
    "fabia": "skoda",
    "octavia": "skoda",
    "corsa": "opel",
    "astra": "opel",
    "cayenne": "porsche",
    "escalade": "cadillac",
    "nexon": "tata",
    "scorpio": "mahindra",
    "helux": "toyota",
    "balta": "toyota",
    "starx": "hyundai",
    "qin-plus": "byd",
    "queen plus": "byd",
    "abadula": "toyota",
    "midroof": "toyota",
    "invincible": "toyota",
    "aeolus": "dongfeng",
    "yo-yo": "dongfeng",
    "m-hero": "dongfeng",
    "icar 03": "chery",
    "eqa": "mercedes",
    "eqb": "mercedes",
    "eqs": "mercedes",
    "190e": "mercedes",
    "fx35": "infiniti",
    "ux 300e": "lexus",
    "lx570": "lexus",
    "obama": "isuzu",
    "visto": "hyundai",
    "smiling": "toyota",
    # BYD, each type on its own so the site can compare them
    "seal 05": "byd",
    "seal 06": "byd",
    "seal u": "byd",
    "sealion 08": "byd",
    "han l": "byd",
    "frigate 07": "byd",
    "leopard 3": "byd",
    "leopard 5": "byd",
    "leopard 8": "byd",
    "leopard 7": "byd",
    "ti3": "byd",
    "bao 5": "byd",
    "e9": "byd",
    "atto": "byd",
    "xia": "byd",
    "model 3": "tesla",
    "model y": "tesla",
    "trailblazer": "chevrolet",
    "wrangler": "jeep",
    "x5": "bmw",
    "x3": "bmw",
}
MODEL_ALIASES = {
    "chr": "c-hr",
    "ch-r": "c-hr",
    "s-presso": "spresso",
    "id4": "id.4",
    "id6": "id.6",
    "id3": "id.3",
    "dmax": "d-max",
    "landcruiser": "land cruiser",
    "corola": "corolla",
    "rav 4": "rav4",
    "haice": "hiace",
    "desire": "dzire",
    "dezire": "dzire",
    "dzier": "dzire",
    "dizayer": "dzire",
    "atoz": "atos",
    "seagul": "seagull",
    "yuanup": "yuan up",
    "tigoo": "tiggo",
    "xtrail": "x-trail",
    "cr-v": "crv",
    "h-1": "h1",
    "estar": "e-star",
    "vits": "vitz",
    "vitiz": "vitz",
    "hailux": "hilux",
    "landcruser": "land cruiser",
    "rav-4": "rav4",
    "swfit": "swift",
    "dyzire": "dzire",
    "speresso": "spresso",
    "celario": "celerio",
    "santafee": "santa fe",
    "santa-fe": "santa fe",
    "avanti": "elantra",
    "terious": "terios",
    "lacer": "lancer",
    "seguel": "seagull",
    "cealion": "sealion",
    "sea-line": "sealion",
    "sea lion": "sealion",
    "leopared": "leopard",
    "qinplus": "qin plus",
    "raiz": "raize",
    "riaze": "raize",
    "paltz": "platz",
    "helux": "hilux",
    "balta": "belta",
    "starx": "starex",
    "qin-plus": "qin plus",
    "queen plus": "qin plus",
    "abadula": "hiace",
    "midroof": "hiace",
    "invincible": "hilux",
    "dolfine": "dolphin",
    "dolphine": "dolphin",
    "dolfin": "dolphin",
    "sea lion 06": "sealion 06",
    "sea lion 07": "sealion 07",
    "sea lion 05": "sealion 05",
    "rava 4": "rav4",
    "santafe": "santa fe",
    "ix 45": "santa fe",
    "ix45": "santa fe",
    "e star": "e-star",
    "nevo q05": "q05",
    "qiyuan q05": "q05",
    "benben": "ben ben",
    "ti3": "leopard 3",
    "atto": "atto 3",
    "coroll": "corolla",
    "bz4": "bz4x",
    "f-150": "f150",
    "thiago": "tiago",
    "avante": "elantra",
    "vigo": "hilux",
    "revo": "hilux",
}
# Short names that are also ordinary words or numbers: only count them right after their brand ("peugeot 2008").
NEEDS_BRAND = {
    "every",
    "note",
    "fit",
    "box",
    "glory",
    "panda",
    "galaxy",
    "seal",
    "partner",
    "520",
    "620",
    "2008",
    "206",
    "207",
    "301",
    "308",
    "406",
    "407",
    "508",
    "3008",
    "5008",
    "nat",
    "zs",
    "uni-t",
    "uni-k",
    "t2",
    "j3",
    "j7",
    "focus",
    "soul",
    "venue",
    "rush",
    "song",
    "han",
    "qin",
    "tang",
    "rio",
    "e2",
    "e3",
    "e5",
    "e6",
    "e7",
    "x3",
    "x5",
    "k5",
    "h1",
    "h6",
    "discovery",
    "defender",
    "uno",
    "crown",
    "aqua",
    "leaf",
    "mitra",
    "bingo",
    "explorer",
    "ranger",
    "everest",
    "logan",
    "clio",
    "polo",
    "qq",
    "lumin",
    "benni",
    "nevo",
    "dashing",
    "traveller",
    "geometry",
    "saba",
    "air ev",
    "aion",
    "glory 580",
    "x-pv",
    "k60",
    "seltos",
    "eq5",
    "t3",
    "l7",
    "j4",
    "pride",
    "liana",
    "a4",
    "a5",
    "a6",
    "q5",
    "q7",
    "x",
    "001",
    "free",
    "view",
    "m5",
    "m7",
    "h5",
    "g6",
    "p7",
    "c5",
    "c10",
    "c11",
    "t60",
    "cobra",
    "ora",
    "poer",
    "scorpio",
    "shark",
    "a05",
    "a06",
    "a07",
    "e07",
    "atto",
    "xia",
    "e9",
    "ti3",
    "bao 5",
}
BRAND_WORDS = {
    "toyota": ["toyota", "ቶዮታ"],
    "suzuki": ["suzuki", "ሱዙኪ"],
    "hyundai": ["hyundai", "ሀዩንዳይ", "ሂዩንዳይ"],
    "kia": ["kia"],
    "nissan": ["nissan", "ኒሳን"],
    "mitsubishi": ["mitsubishi", "mitsubushi", "mistbushi", "mitsubshi", "ሚትሱቢሺ"],
    "honda": ["honda"],
    "mazda": ["mazda"],
    "daihatsu": ["daihatsu"],
    "isuzu": ["isuzu", "አይሱዙ"],
    "byd": ["byd", "ቢዋይዲ"],
    "jetour": ["jetour"],
    "chery": ["chery", "cherry"],
    "changan": ["changan", "chang an", "chang'an", "changih", "chanagan", "changen", "qiyuan", "nevo"],
    "dongfeng": ["dongfeng", "dong feng"],
    "geely": ["geely"],
    "bestune": ["bestune"],
    "neta": ["neta"],
    "wuling": ["wuling"],
    "gac": ["gac"],
    "mg": ["mg"],
    "haval": ["haval"],
    "jac": ["jac"],
    "lifan": ["lifan"],
    "karry": ["karry"],
    "dfsk": ["dfsk"],
    "zeekr": ["zeekr"],
    "leapmotor": ["leapmotor"],
    "volkswagen": ["volkswagen", "vw", "ቮልስዋገን"],
    "mercedes": ["mercedes", "benz", "benze", "መርሴዲስ"],
    "bmw": ["bmw"],
    "audi": ["audi"],
    "peugeot": ["peugeot", "ፔጆ"],
    "renault": ["renault"],
    "land rover": ["land rover", "range rover"],
    "fiat": ["fiat"],
    "ford": ["ford"],
    "tesla": ["tesla"],
    "chevrolet": ["chevrolet"],
    "jeep": ["jeep"],
    "lexus": ["lexus"],
    "subaru": ["subaru"],
    "volvo": ["volvo"],
    "hongqi": ["hongqi", "hong qi"],
    "xpeng": ["xpeng"],
    "nio": ["nio"],
    "li auto": ["li auto", "lixiang"],
    "aito": ["aito"],
    "seres": ["seres"],
    "deepal": ["deepal"],
    "avatr": ["avatr"],
    "voyah": ["voyah"],
    "lynk": ["lynk"],
    "jaecoo": ["jaecoo"],
    "omoda": ["omoda"],
    "exeed": ["exeed"],
    "kaiyi": ["kaiyi"],
    "baic": ["baic"],
    "foton": ["foton"],
    "great wall": ["great wall", "gwm"],
    "haima": ["haima"],
    "skywell": ["skywell"],
    "maxus": ["maxus"],
    "buick": ["buick"],
    "iveco": ["iveco"],
    "higer": ["higer"],
    "skoda": ["skoda"],
    "opel": ["opel"],
    "porsche": ["porsche"],
    "infiniti": ["infiniti", "infinity"],
    "cadillac": ["cadillac"],
    "dodge": ["dodge"],
    "gmc": ["gmc"],
    "tata": ["tata"],
    "mahindra": ["mahindra"],
    "proton": ["proton"],
}
CAR_BRANDS = set(BRAND_WORDS)

PHONE = re.compile(r"(\+?251[\s-]?|0)?9\d{2}[\s-]?\d{3}[\s-]?\d{3}|\+?251[\s-]?\d{2}[\s-]?\d{3}[\s-]?\d{4}")
HANDLE = re.compile(r"@\w{3,}")
YEAR = re.compile(r"\b(19[89]\d|20[0-3]\d)\b")
HOURS = re.compile(r"(\d[\d,\.]*)\s*(?:hrs?|hours?|ሰዓት)\b", re.I)
KM = re.compile(r"(\d[\d,\.]*)\s*(k)?\s*(?:km|ኪ\.?ሜ)", re.I)
# "3.2 million", "3,200,000 birr", "ዋጋ 2.5 ሚሊየን", "1.8M"
PRICE = re.compile(
    r"(\d[\d,\.]*)\s*(million|mil|m|ሚሊየን|ሚሊዮን|k|thousand|ሺ|shi|sh)?(?![a-z])\s*(?:birr|br|etb|ብር)?"
    r"(?!\s*(?:km|hrs?|hours?|kva|kw|hp|cc|ሰዓት))",
    re.I,
)
DIRECT_CUE = re.compile(r"(price|ዋጋ|waga|etb|birr|ብር)\s*[:.\-#=]*\s*$", re.I)
PRICE_CUE = re.compile(r"(price|ዋጋ|waga|birr|ብር|etb|million|ሚሊየን|ሚሊዮን)", re.I)
# "ዋጋ 2.5" / "Waga.5.6" / "price: 4.2" with no unit: sellers mean millions of birr.
BARE_MILLIONS = re.compile(r"(?:ዋጋ|waga|price)\s*[:.\-#=]*\s*(\d{1,3}(?:\.\d{1,2})?)(?![\d,])", re.I)
HOUSE = re.compile(
    r"(መኖርያ ቤት|መኖሪያ ቤት|ቤት ይሸጣል|ኮንዶሚኒየም|condominium|apartment|villa|\bg\+\d|\d+\s*m²|\d+\s*m2\b|\d+\s*ካሬ|"
    r"real estate|house for sale|ቦታ ይሸጣል|ሊዝ ቦታ)",
    re.I,
)
ELECTRIC_MODELS = {
    "seagull",
    "q05",
    "nevo q05",
    "qiyuan q05",
    "a05",
    "a06",
    "a07",
    "e07",
    "ben ben",
    "benben",
    "leopard 3",
    "ti3",
    "seal u",
    "sealion 07",
    "sealion 08",
    "e9",
    "atto",
    "xia",
    "song l",
    "han l",
    "yuan pro",
    "dolphin",
    "atto 3",
    "atto 2",
    "yuan",
    "yuan up",
    "yuan plus",
    "han",
    "id.3",
    "id.4",
    "id.5",
    "id.6",
    "ioniq",
    "e2",
    "e3",
    "e5",
    "e6",
    "e7",
    "seal",
    "sealion",
    "bz3",
    "bz3x",
    "bz4x",
    "nammi",
    "e-star",
    "eq5",
    "lumin",
    "benni",
    "neta v",
    "neta u",
    "neta aya",
    "neta x",
    "aion",
    "geometry",
    "panda",
    "air ev",
    "bingo",
    "model 3",
    "model y",
    "leaf",
    "ev6",
    "mg4",
}
ELECTRIC = re.compile(r"(\belectric\b|\bev\b|ኤሌክትሪክ|ኤሌትሪክ|ኤሌክትሪክ መኪና|\bbev\b|\bkwh\b|full charge|ባትሪ)", re.I)
ELECTRIC_STRONG = re.compile(r"(full(?:y|ly)?\s*electric|pure\s*electric|100\s*%\s*electric|electric\s*(?:car|vehicle|suv)|"
                             r"\bbev\b|\b\d{2,3}(?:\.\d)?\s*kwh\b|"
                             r"ኤሌክትሪክ መኪና|ሙሉ ኤሌክትሪክ|\bev\b(?!\s*mode)|range\s*[:.-]*\s*\d{3}\s*km)", re.I)
PLUGIN = re.compile(
    r"(\bphev\b|\bp\d{3}e\b|e-hybrid|\bt8\b recharge|\b\d{3}e\b|\bdm-?[ip]\b|\bdm\s?i\b|\bdmi\b|"
    r"plug-?in|plug in|\berev\b|range extender|ሪቻርጅ|ቻርጅ የሚደረግ)",
    re.I,
)
# BYD models sold only as plug-in hybrids in Ethiopia.
PLUGIN_MODELS = {
    "shark",
    "song pro",
    "destroyer 05",
    "chazor",
    "leopard 5",
    "leopard 7",
    "leopard 8",
    "bao 5",
    "qin l",
    "frigate 07",
    "seal 05",
    "seal 06",
}
HYBRID = re.compile(
    r"(hybrid|hybird|hybride|ሃይብሪድ|ሀይብሪድ|ሐይብሪድ|ሃይብሪድ|ሀይብርድ|ሃይብርድ|\bhev\b|\bphev\b|\bdm-?[ip]\b|"
    r"\bdm\s?i\b|plug-in|plug in|\berev\b|range extender|ድቅል)",
    re.I,
)
REGIONS = {
    "addis": ["addis", "አዲስ", "a.a", "bole", "ቦሌ"],
    "oromia": ["adama", "nazret", "አዳማ", "oromia", "bishoftu"],
    "amhara": ["bahir dar", "ባሕር ዳር", "gondar", "dessie", "amhara"],
    "sidama": ["hawassa", "ሐዋሳ", "awasa"],
    "tigray": ["mekelle", "መቀሌ"],
    "dire_dawa": ["dire dawa", "ድሬ"],
}
KM_PER_HOUR = 40  # cars: km turned into engine-hour equivalents so one curve shape fits all


@dataclass
class Row:
    family: str
    brand: str
    model: str
    powertrain: str
    year_made: int | None
    hours: float | None
    price_birr: float
    region: str
    condition: str
    date_seen: str
    source: str
    url_or_note: str


def scrub(text: str) -> str:
    """Remove phone numbers and @handles. Run before storing or logging anything."""
    return HANDLE.sub("[handle]", PHONE.sub("[phone]", text))


def _num(s: str) -> float:
    # "11,800.000" and "4.800.000": a dot followed by exactly three digits at the end is a thousands mark.
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):  # "2.500,000", "11,800.000", "4.800.000": all thousands marks
        return float(re.sub(r"[.,]", "", s))
    if "," in s and re.search(r"\.\d{3}$", s):
        s = s.replace(".", "")
    s = s.replace(",", "")
    return float(s) if s.count(".") <= 1 else float(s.replace(".", ""))


def _has(word: str, low: str) -> bool:
    """Latin words must match whole ("mill" is not in "million"); Amharic matches as a substring."""
    return bool(re.search(rf"\b{re.escape(word)}\b", low)) if word.isascii() else word in low


def _first(words: dict[str, list[str]], low: str, default: str) -> str:
    return next((k for k, ws in words.items() if any(_has(w, low) for w in ws)), default)


def parse_price(text: str) -> float | None:
    """Pick the price: the biggest birr amount near a price cue, ignoring years and small numbers."""
    best = None
    text = re.sub(r"(\d{1,3}),\s(\d{3})\b", r"\1,\2", re.sub(r"[ \t]{2,}", " ", text))  # "650, 000", wide gaps
    for m in PRICE.finditer(text):
        window = text[max(0, m.start() - 25) : m.end() + 12]
        unit = (m.group(2) or "").lower()
        if not (unit or PRICE_CUE.search(window)):
            continue
        try:
            v = _num(m.group(1))
        except ValueError:
            continue
        million = unit in {"million", "mil", "m", "ሚሊየን", "ሚሊዮን"}
        if million and v >= 100_000:  # "2,400,000 million birr": the unit is repeated, not a multiplier
            million = False
        v *= 1e6 if million else 1e3 if unit in {"k", "thousand", "ሺ", "shi", "sh"} else 1
        if unit == "" and 1980 <= v <= 2039:
            continue
        # "ETB 1.1" / "price: 4.5" mean millions, "ETB 1,800" means thousands (mekina.net feed, many brokers).
        if unit == "" and DIRECT_CUE.search(text[max(0, m.start() - 12) : m.start()]):
            if v <= 150 and not re.fullmatch(r"\d{1,3}(,\d{3})+", m.group(1)):
                v *= 1e6
            elif 1_000 <= v < 20_000:
                v *= 1e3
        if 20_000 <= v <= 500_000_000 and (best is None or v > best):
            best = v
    if best is None and (m := BARE_MILLIONS.search(text)):
        v = float(m.group(1))
        if 0.2 <= v <= 150:
            best = v * 1e6
    return best


def powertrain(low: str, model: str) -> str:
    """fuel, hybrid (normal, self-charging), plugin (plug-in / DM-i / range extender) or electric."""
    if PLUGIN.search(low) or model in PLUGIN_MODELS:
        return "plugin"
    if HYBRID.search(low):
        return "hybrid"
    if model in ELECTRIC_MODELS or (model in {"song plus", "song", "qin", "tang"} and "dm" not in low):
        return "electric"
    # A known fuel model (RAV4, Corolla…) is electric only with a clear cue: "electric seats/windows" and
    # "ባትሪ" (battery) appear in ordinary and hybrid posts too.
    if ELECTRIC_STRONG.search(low) or (model in ("", "unknown") and ELECTRIC.search(low)):
        return "electric"
    return "fuel"


NOT_SALE = ("for rent", "ለኪራይ", "ኪራይ", "wanted", "እንፈልጋለን", "per day", "በቀን", "per month rent")
_MODEL_ORDER = sorted(MODELS, key=len, reverse=True)
NEW_CAR = re.compile(r"(brand new|\b0\s?km\b|\bzero km\b|\b00\s?km\b|ዜሮ ኪ|አዲስ መኪና|not used in ethiopia|\bnew car\b|from factory)", re.I)


def find_brand(low: str) -> str:
    hits = [(m.start(), b) for b, ws in BRAND_WORDS.items() for w in ws if (m := re.search(_word(w), low))]
    return min(hits)[1] if hits else "unknown"


def _word(w: str) -> str:
    return re.escape(w) if not w.isascii() else rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])"


def find_model(low: str) -> tuple[str, re.Match | None]:
    for m in _MODEL_ORDER:
        if m in NEEDS_BRAND:
            bw = "|".join(re.escape(w) for w in BRAND_WORDS.get(MODELS[m], []))
            hit = bw and re.search(rf"(?:{bw})[\s:.\-]*(?:model[\s:.\-]*)?{re.escape(m)}(?![\w-])", low)
        else:
            hit = re.search(rf"(?<![\w-]){re.escape(m)}(?![\w-])", low)
        if hit:
            return m, hit
    return "unknown", None


def parse_post(text: str, date_seen: str, source: str, ref: str = "") -> Row | None:
    """One post -> one Row, or None if it is not a priced machine/car sale."""
    clean = scrub(unicodedata.normalize("NFKC", text))
    # "MAKE :--Toyota", "Model__Vitz": separators glued to the value hide the word.
    low = re.sub(r"[:=]\s*[-_>~]+\s*|_{2,}|\*{2,}|-{2,}|\.{2,}", " ", clean.lower()).replace("\xa0", " ")
    price = parse_price(clean)
    if HOUSE.search(clean) or price is None or any(w in low for w in NOT_SALE):
        return None
    machine = _first({k: v for k, v in FAMILY_WORDS.items() if k != "car"}, low, "")
    model, mhit = find_model(low)
    car_brand = find_brand(low)
    if machine:
        family = machine
    elif model != "unknown" or car_brand != "unknown" or any(_has(w, low) for w in FAMILY_WORDS["car"]):
        family = "car"
    else:
        return None
    # A model named like a year ("Peugeot 2008") must not be read as the year.
    ylow = low[: mhit.start()] + " " + low[mhit.end() :] if mhit and model.isdigit() else low
    years = [int(y) for y in YEAR.findall(ylow) if int(y) <= int(date_seen[:4]) + 1]
    hours = None
    if m := HOURS.search(clean):
        hours = _num(m.group(1))
    elif m := KM.search(clean):
        hours = _num(m.group(1)) * (1000 if m.group(2) else 1) / KM_PER_HOUR
    cond = (
        "new"
        if family == "car" and NEW_CAR.search(low)
        else "good"
        if re.search(r"(excellent|like new|clean|ንፁህ|very good)", low)
        else "poor"
        if re.search(r"(needs repair|damaged|ጥገና|accident)", low)
        else "average"
    )
    if family == "car":
        brand = MODELS[model] if model != "unknown" else car_brand
    else:
        brand = next((b for b in BRANDS if re.search(rf"\b{re.escape(b)}\b", low)), "unknown")
        model = "unknown" if model != "unknown" and MODELS[model] not in BRANDS else model
        brand = "caterpillar" if brand == "cat" else brand
    return Row(
        family=family,
        brand=brand,
        model=MODEL_ALIASES.get(model, model),
        powertrain=powertrain(low, model) if family == "car" else "fuel",
        year_made=years[0] if years else None,
        hours=hours,
        price_birr=price,
        region=_first(REGIONS, low, "unknown"),
        condition=cond,
        date_seen=date_seen,
        source=source,
        url_or_note=ref,
    )


def as_dict(r: Row) -> dict:
    return asdict(r)
