"""Text the server itself writes to people (notifications and push messages), in the reader's language."""

CROP_NAMES = {
    'Tomato': {'hi': 'टमाटर', 'bn': 'টমেটো', 'mr': 'टोमॅटो', 'te': 'టమాటా', 'ta': 'தக்காளி'},
    'Onion': {'hi': 'प्याज़', 'bn': 'পেঁয়াজ', 'mr': 'कांदा', 'te': 'ఉల్లిపాయ', 'ta': 'வெங்காயம்'},
    'Wheat': {'hi': 'गेहूं', 'bn': 'গম', 'mr': 'गहू', 'te': 'గోధుమ', 'ta': 'கோதுமை'},
    'Cotton': {'hi': 'कपास', 'bn': 'তুলা', 'mr': 'कापूस', 'te': 'పత్తి', 'ta': 'பருத்தி'},
    'Soybean': {'hi': 'सोयाबीन', 'bn': 'সয়াবিন', 'mr': 'सोयाबीन', 'te': 'సోయాబీన్', 'ta': 'சோயாபீன்'},
}
# The app stores a language as its own name; the same list as js/langs.js.
LANGUAGE_CODES = {'English': 'en', 'हिंदी': 'hi', 'বাংলা': 'bn', 'मराठी': 'mr', 'తెలుగు': 'te', 'தமிழ்': 'ta'}

GRADES = ('Premium Quality', 'Grade A', 'Grade B')
GRIEVANCE_WORDS = ('Quality dispute', 'Payment delay', 'Logistics issue', 'Buyer unreachable', 'Other', 'Chat report', 'Contract dispute', 'Submitted', 'Under Review', 'Resolved')
# Fixed words that go inside a message. They are the app's own translations (js/lang/): a test compares them.
WORDS = {
    'Offer Accepted': {'hi': 'बोली स्वीकार', 'mr': 'बोली स्वीकारली', 'bn': 'অফার গৃহীত', 'te': 'ఆఫర్ అంగీకరించారు', 'ta': 'ஆஃபர் ஏற்கப்பட்டது'},
    'Picked Up': {'hi': 'उठाया गया', 'mr': 'उचलले', 'bn': 'মাল তোলা হয়েছে', 'te': 'పికప్ అయింది', 'ta': 'எடுத்துச் செல்லப்பட்டது'},
    'In Transit': {'hi': 'रास्ते में', 'mr': 'वाटेत', 'bn': 'পথে আছে', 'te': 'రవాణాలో ఉంది', 'ta': 'வழியில் உள்ளது'},
    'Delivered': {'hi': 'पहुँचा दिया', 'mr': 'पोहोचवले', 'bn': 'পৌঁছে গেছে', 'te': 'డెలివరీ అయింది', 'ta': 'ஒப்படைக்கப்பட்டது'},
    'Payment Received': {'hi': 'भुगतान मिला', 'mr': 'पैसे मिळाले', 'bn': 'টাকা পাওয়া গেছে', 'te': 'చెల్లింపు అందింది', 'ta': 'பணம் பெறப்பட்டது'},
    'Premium Quality': {'hi': 'प्रीमियम गुणवत्ता', 'mr': 'प्रीमियम गुणवत्ता', 'bn': 'প্রিমিয়াম মান', 'te': 'ప్రీమియం నాణ్యత', 'ta': 'பிரீமியம் தரம்'},
    'Grade A': {'hi': 'ग्रेड A', 'mr': 'ग्रेड A', 'bn': 'গ্রেড এ', 'te': 'గ్రేడ్ ఏ', 'ta': 'தரம் ஏ'},
    'Grade B': {'hi': 'ग्रेड B', 'mr': 'ग्रेड B', 'bn': 'গ্রেড বি', 'te': 'గ్రేడ్ బి', 'ta': 'தரம் பி'},
    'Quality dispute': {'hi': 'गुणवत्ता विवाद', 'mr': 'गुणवत्ता वाद', 'bn': 'মান নিয়ে বিবাদ', 'te': 'నాణ్యత వివాదం', 'ta': 'தரம் குறித்த தகராறு'},
    'Payment delay': {'hi': 'भुगतान में देरी', 'mr': 'पेमेंटमध्ये उशीर', 'bn': 'পেমেন্টে দেরি', 'te': 'చెల్లింపు ఆలస్యం', 'ta': 'பணம் தாமதம்'},
    'Logistics issue': {'hi': 'परिवहन समस्या', 'mr': 'वाहतूक समस्या', 'bn': 'পরিবহন সমস্যা', 'te': 'రవాణా సమస్య', 'ta': 'போக்குவரத்துச் சிக்கல்'},
    'Buyer unreachable': {'hi': 'खरीदार से संपर्क नहीं हो रहा', 'mr': 'खरेदीदाराशी संपर्क होत नाही', 'bn': 'ক্রেতাকে পাওয়া যাচ্ছে না', 'te': 'కొనుగోలుదారు అందుబాటులో లేరు', 'ta': 'வாங்குபவரைத் தொடர்பு கொள்ள முடியவில்லை'},
    'Other': {'hi': 'अन्य', 'mr': 'इतर', 'bn': 'অন্যান্য', 'te': 'ఇతరం', 'ta': 'மற்றவை'},
    'Chat report': {'hi': 'चैट शिकायत', 'mr': 'चॅट तक्रार', 'bn': 'চ্যাট রিপোর্ট', 'te': 'చాట్ రిపోర్ట్', 'ta': 'அரட்டைப் புகார்'},
    'Contract dispute': {'hi': 'सौदा विवाद', 'mr': 'करार वाद', 'bn': 'চুক্তি বিবাদ', 'te': 'ఒప్పంద వివాదం', 'ta': 'ஒப்பந்தத் தகராறு'},
    'Submitted': {'hi': 'जमा किया', 'mr': 'सादर केले', 'bn': 'জমা হয়েছে', 'te': 'సమర్పించారు', 'ta': 'சமர்ப்பிக்கப்பட்டது'},
    'Under Review': {'hi': 'समीक्षा में', 'mr': 'तपासणीत', 'bn': 'পর্যালোচনা চলছে', 'te': 'సమీక్షలో ఉంది', 'ta': 'பரிசீலனையில்'},
    'Resolved': {'hi': 'हल हुई', 'mr': 'निराकरण झालेल्या', 'bn': 'সমাধান হয়েছে', 'te': 'పరిష్కరించారు', 'ta': 'தீர்க்கப்பட்டது'},
}

MESSAGES: dict[str, dict[str, str]] = {}


def add(entries):
    """Feature modules register their own message keys here."""
    MESSAGES.update(entries)


def code(language):
    return LANGUAGE_CODES.get(language, 'en')


def crop_name(language, crop):
    return CROP_NAMES.get(crop, {}).get(code(language), crop)


def word(language, text):
    """A stage, grade or grievance word in this language; anything else is left as it is."""
    return WORDS.get(text, {}).get(code(language), text)


def msg(language, key, **params):
    entry = MESSAGES[key]
    if 'crop' in params:
        params['crop'] = crop_name(language, params['crop'])
    return entry.get(code(language), entry['en']).format(**params)


def language_of(conn, user_id):
    row = conn.execute('SELECT language FROM users WHERE id = ?', (user_id,)).fetchone()
    return row['language'] if row else 'English'


def rupees(value):
    return f'₹{value:,.0f}' if float(value).is_integer() else f'₹{value:,.2f}'
