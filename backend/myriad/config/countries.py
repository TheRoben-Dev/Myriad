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
