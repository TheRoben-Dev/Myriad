"""Countries that Myriad can find statistics for: their names in English and Swedish."""

# In Eurostat's tables. The others are looked up at the World Bank.
EUROPE = {
    "AT": ("Austria", "Österrike"), "BE": ("Belgium", "Belgien"), "BG": ("Bulgaria", "Bulgarien"),
    "CY": ("Cyprus", "Cypern"), "CZ": ("Czechia", "Tjeckien"), "DE": ("Germany", "Tyskland"),
    "DK": ("Denmark", "Danmark"), "EE": ("Estonia", "Estland"), "ES": ("Spain", "Spanien"),
    "FI": ("Finland", "Finland"), "FR": ("France", "Frankrike"), "GR": ("Greece", "Grekland"),
    "HR": ("Croatia", "Kroatien"), "HU": ("Hungary", "Ungern"), "IE": ("Ireland", "Irland"),
    "IS": ("Iceland", "Island"), "IT": ("Italy", "Italien"), "LT": ("Lithuania", "Litauen"),
    "LU": ("Luxembourg", "Luxemburg"), "LV": ("Latvia", "Lettland"), "MT": ("Malta", "Malta"),
    "NL": ("the Netherlands", "Nederländerna"), "NO": ("Norway", "Norge"), "PL": ("Poland", "Polen"),
    "PT": ("Portugal", "Portugal"), "RO": ("Romania", "Rumänien"), "SE": ("Sweden", "Sverige"),
    "SI": ("Slovenia", "Slovenien"), "SK": ("Slovakia", "Slovakien"),
}  # fmt: skip
OTHERS = {
    "AU": ("Australia", "Australien"), "BR": ("Brazil", "Brasilien"), "CA": ("Canada", "Kanada"),
    "CH": ("Switzerland", "Schweiz"), "CN": ("China", "Kina"),
    "GB": ("the United Kingdom", "Storbritannien"), "IN": ("India", "Indien"),
    "JP": ("Japan", "Japan"), "KR": ("South Korea", "Sydkorea"), "MX": ("Mexico", "Mexiko"),
    "NZ": ("New Zealand", "Nya Zeeland"), "TH": ("Thailand", "Thailand"),
    "TR": ("Türkiye", "Turkiet"), "US": ("the United States", "USA"),
    "VN": ("Vietnam", "Vietnam"), "ZA": ("South Africa", "Sydafrika"),
}  # fmt: skip
COUNTRIES = EUROPE | OTHERS
MORE_NAMES = {"US": ("usa", "america", "amerika"), "GB": ("uk", "england", "scotland", "skottland"),
              "TR": ("turkey",), "NL": ("netherlands", "holland")}  # fmt: skip

# Larger cities, so that a goal that only names one is not taken to be about the user's own country. The
# model names the country of other places. Left out: names that are ordinary words, such as Nice.
CITIES = {
    "AT": ("vienna", "wien", "salzburg", "innsbruck"), "AU": ("sydney", "melbourne", "brisbane"),
    "BE": ("brussels", "bryssel", "antwerp", "antwerpen"), "BG": ("sofia",),
    "BR": ("são paulo", "rio de janeiro"), "CA": ("toronto", "vancouver", "montreal"),
    "CH": ("zurich", "zürich", "geneva", "genève", "basel"), "CN": ("beijing", "peking", "shanghai"),
    "CY": ("nicosia", "limassol"), "CZ": ("prague", "prag", "brno"),
    "DE": ("berlin", "hamburg", "munich", "münchen", "cologne", "köln", "frankfurt", "stuttgart",
           "düsseldorf", "leipzig", "dresden"),
    "DK": ("copenhagen", "köpenhamn", "københavn", "aarhus", "århus", "odense", "aalborg", "ålborg",
           "roskilde", "helsingör", "helsingør"),
    "EE": ("tallinn", "tartu"),
    "ES": ("madrid", "barcelona", "valencia", "seville", "sevilla", "málaga", "malaga", "alicante",
           "bilbao", "palma"),
    "FI": ("helsinki", "helsingfors", "tampere", "tammerfors", "turku", "åbo", "espoo", "esbo"),
    "FR": ("paris", "marseille", "lyon", "toulouse", "bordeaux", "strasbourg"),
    "GB": ("london", "manchester", "birmingham", "edinburgh", "glasgow", "liverpool", "bristol"),
    "GR": ("athens", "aten", "thessaloniki"), "HR": ("zagreb", "dubrovnik"), "HU": ("budapest",),
    "IE": ("dublin", "galway"), "IN": ("mumbai", "delhi", "bangalore"), "IS": ("reykjavik", "reykjavík"),
    "IT": ("rome", "rom", "milan", "milano", "naples", "neapel", "florence", "florens", "turin", "venice",
           "venedig"),
    "JP": ("tokyo", "kyoto", "osaka"), "KR": ("seoul",), "LT": ("vilnius", "kaunas"), "LV": ("riga",),
    "MT": ("valletta",), "MX": ("mexico city",),
    "NL": ("amsterdam", "rotterdam", "the hague", "haag", "utrecht", "eindhoven"),
    "NO": ("oslo", "bergen", "trondheim", "stavanger", "tromsø", "tromsö"), "NZ": ("auckland",),
    "PL": ("warsaw", "warszawa", "kraków", "krakow", "gdańsk", "gdansk", "wrocław"),
    "PT": ("lisbon", "lissabon", "porto"), "RO": ("bucharest", "bukarest"),
    "SE": ("stockholm", "göteborg", "gothenburg", "malmö", "uppsala", "västerås", "örebro", "linköping",
           "helsingborg", "jönköping", "norrköping", "lund", "umeå", "gävle", "luleå", "karlstad"),
    "SI": ("ljubljana",), "SK": ("bratislava",), "TH": ("bangkok",), "TR": ("istanbul", "ankara"),
    "US": ("new york", "los angeles", "chicago", "san francisco", "boston", "seattle", "miami"),
    "ZA": ("cape town", "kapstaden", "johannesburg"),
}  # fmt: skip
