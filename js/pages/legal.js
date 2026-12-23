// @ts-check
// The privacy notice and the terms of use, in all six languages (Bengali, Telugu and Tamil are in js/lang/legal/).
//
// THESE ARE DRAFTS. They describe what the software really does (see docs/PRIVACY.md) and were written by the developers, not by a lawyer;
// the other texts are machine-assisted translations. A qualified person must review all of them before the service is offered to the public.
// The screen says so, in the reader's language. When the text changes in a way that matters, raise POLICY_VERSION in server/config.py:
// everybody is then asked to accept again.
import { currentLangCode, t } from '../i18n.js';
import * as BN from '../lang/legal/bn.js';
import * as TA from '../lang/legal/ta.js';
import * as TE from '../lang/legal/te.js';
import { esc } from '../util.js';
import { pageWrap } from './shared.js';

/** @type {Record<string, {title: string, body: string[]}>} */
const PRIVACY = {
  en: {
    title: 'Privacy notice',
    body: [
      '## Who we are',
      'Kisan Mitra is a student project (Smart India Hackathon 2026, problem statement 26132). Today it is run by its developers, not by a registered company. Contact: use the security/contact address on the project page on GitHub.',
      '## What we keep, and why',
      '- **Your account:** name, phone number, role (farmer, buyer or FPO operator), location, company or FPO name, language. To run your account and show you to the people you trade with.',
      '- **Your phone number** is checked with a one-time code sent by SMS (through MSG91). Codes are stored only as a keyed hash and expire in minutes.',
      '- **Your email address** (optional, only if you add one): used to send you a sign-in code when a text message does not arrive, through the mail service this server is set up with. You can remove it on your profile page.',
      '- **Your trading records:** lots (with an optional photo), bids, orders, forward contracts, ratings, chat messages and photos, grievances, price reports and alerts. To make trades work, and so that both sides keep a record.',
      '- **Buyers and FPO operators:** PAN, GSTIN, FSSAI or registration numbers and the documents you attach, to verify the business. Only you and the administrators can see them.',
      '- **Advance payments:** the amount, order and Razorpay payment reference. Card, UPI and bank details go to Razorpay and never reach us.',
      '- **Security records:** your sign-in sessions (address and browser name), and a log of actions for fraud and abuse checks.',
      '- **Push notifications:** the address your browser gives us for notifications, if you switch them on.',
      '## Who else receives some of it',
      '- **Anthropic** (the Claude model): a photo you ask us to check (crop health, quality) and the questions you type to the assistant. We do not send your name or phone number. The photo is not kept by us; a small copy of the crop-health result stays in your history.',
      '- **MSG91** (SMS): your phone number and the code. **Razorpay**: payment details you type into its window. **Open-Meteo** and **OpenStreetMap**: the place or coordinates you ask the weather for, sent from your browser. **Google Fonts**: your browser fetches the fonts from Google. **Your hosting and storage providers** hold the data for us.',
      '- Other users see your name, role, location, company and ratings. A phone number is shown to a trading partner only after an order is accepted.',
      '- We do not sell your data and do not use it for advertising.',
      '## How long we keep it',
      '- Notifications 90 days. Sign-in sessions until they expire (then 30 days). The security log 365 days.',
      '- Orders, offers, contracts, ratings, grievances and payment records are kept after you leave, because the other side relies on them and accounting rules may require it. They keep the name you used at the time, but not your phone number, password or documents.',
      '- Chat text you wrote to a trading partner stays with that partner for 365 days after you delete your account, for disputes, then is erased. Photos you sent are erased at once.',
      '- Identity documents are erased when you delete your account.',
      '## Your choices',
      '- **See and download your data:** Profile → "Download my data".',
      '- **Correct it:** Profile → edit.',
      '- **Delete your account:** Profile → delete account. Your name, number, password, documents, alerts and notifications are erased at once.',
      '- Turn notifications off in your browser or in the app. Ask us anything by writing to the contact above.',
      '## Children',
      'Kisan Mitra is for adults who trade farm produce. Do not register if you are under 18.',
      '## Changes',
      'When this notice changes in a way that matters we will ask you to read and accept it again.',
    ],
  },
  hi: {
    title: 'गोपनीयता सूचना',
    body: [
      '## हम कौन हैं',
      'किसान मित्र एक छात्र परियोजना है (स्मार्ट इंडिया हैकाथॉन 2026, समस्या 26132)। इसे अभी इसके डेवलपर चलाते हैं, कोई पंजीकृत कंपनी नहीं। संपर्क: GitHub पर परियोजना पृष्ठ का संपर्क पता।',
      '## हम क्या रखते हैं और क्यों',
      '- **आपका खाता:** नाम, फ़ोन नंबर, भूमिका (किसान, खरीदार या FPO संचालक), स्थान, कंपनी/FPO का नाम, भाषा। खाता चलाने और व्यापार के साथियों को आपको दिखाने के लिए।',
      '- **आपका फ़ोन नंबर** SMS (MSG91 के ज़रिए) से भेजे एक बार के कोड से जाँचा जाता है। कोड केवल कुंजी वाले हैश के रूप में रखा जाता है और कुछ मिनट में ख़त्म हो जाता है।',
      '- **आपका ईमेल पता** (वैकल्पिक, केवल अगर आप जोड़ें): SMS न पहुँचने पर साइन-इन कोड भेजने के लिए, इस सर्वर की मेल सेवा के ज़रिए। आप इसे अपनी प्रोफ़ाइल से हटा सकते हैं।',
      '- **आपके व्यापार के रिकॉर्ड:** लॉट (वैकल्पिक फ़ोटो सहित), बोली, ऑर्डर, फ़ॉरवर्ड कॉन्ट्रैक्ट, रेटिंग, चैट संदेश और फ़ोटो, शिकायतें, भाव रिपोर्ट और अलर्ट। ताकि व्यापार चले और दोनों पक्षों के पास रिकॉर्ड रहे।',
      '- **खरीदार और FPO संचालक:** PAN, GSTIN, FSSAI या पंजीकरण संख्या और आपके लगाए दस्तावेज़, व्यवसाय की जाँच के लिए। इन्हें केवल आप और प्रशासक देख सकते हैं।',
      '- **अग्रिम भुगतान:** राशि, ऑर्डर और Razorpay का भुगतान संदर्भ। कार्ड, UPI और बैंक विवरण Razorpay के पास जाते हैं, हमारे पास नहीं।',
      '- **सुरक्षा रिकॉर्ड:** आपके साइन-इन सत्र (पता और ब्राउज़र का नाम) और धोखाधड़ी/दुरुपयोग की जाँच के लिए गतिविधि लॉग।',
      '- **पुश सूचनाएँ:** यदि आप चालू करें तो सूचना के लिए आपके ब्राउज़र का दिया पता।',
      '## और किसे कुछ जानकारी मिलती है',
      '- **Anthropic** (Claude मॉडल): जो फ़ोटो आप जाँच के लिए देते हैं (फ़सल की सेहत, गुणवत्ता) और सहायक से पूछे गए सवाल। हम आपका नाम या फ़ोन नंबर नहीं भेजते। फ़ोटो हम नहीं रखते; फ़सल-सेहत के नतीजे की छोटी प्रति आपके इतिहास में रहती है।',
      '- **MSG91** (SMS): आपका फ़ोन नंबर और कोड। **Razorpay**: भुगतान विंडो में आपके भरे विवरण। **Open-Meteo** और **OpenStreetMap**: मौसम के लिए आपका चुना स्थान या निर्देशांक, आपके ब्राउज़र से भेजे जाते हैं। **Google Fonts**: आपका ब्राउज़र फ़ॉन्ट Google से लेता है। **होस्टिंग और स्टोरेज प्रदाता** हमारी ओर से डेटा रखते हैं।',
      '- अन्य उपयोगकर्ता आपका नाम, भूमिका, स्थान, कंपनी और रेटिंग देखते हैं। फ़ोन नंबर व्यापार-साथी को ऑर्डर स्वीकार होने के बाद ही दिखता है।',
      '- हम आपका डेटा बेचते नहीं और विज्ञापन के लिए उपयोग नहीं करते।',
      '## कितने समय रखते हैं',
      '- सूचनाएँ 90 दिन। साइन-इन सत्र समाप्त होने तक (फिर 30 दिन)। सुरक्षा लॉग 365 दिन।',
      '- ऑर्डर, प्रस्ताव, कॉन्ट्रैक्ट, रेटिंग, शिकायतें और भुगतान रिकॉर्ड आपके जाने के बाद भी रहते हैं क्योंकि दूसरा पक्ष उन पर निर्भर है और लेखा नियमों में ज़रूरी हो सकता है। उन पर उस समय का आपका नाम रहता है, पर फ़ोन नंबर, पासवर्ड या दस्तावेज़ नहीं।',
      '- व्यापार-साथी को लिखा चैट पाठ खाता हटाने के बाद विवाद के लिए 365 दिन उसी साथी के पास रहता है, फिर मिटा दिया जाता है। आपके भेजे फ़ोटो तुरंत मिटते हैं।',
      '- पहचान दस्तावेज़ खाता हटाते ही मिटा दिए जाते हैं।',
      '## आपके विकल्प',
      '- **अपना डेटा देखें और डाउनलोड करें:** प्रोफ़ाइल → "मेरा डेटा डाउनलोड करें"।',
      '- **सुधारें:** प्रोफ़ाइल → संपादित करें।',
      '- **खाता हटाएँ:** प्रोफ़ाइल → खाता हटाएँ। आपका नाम, नंबर, पासवर्ड, दस्तावेज़, अलर्ट और सूचनाएँ तुरंत मिट जाती हैं।',
      '- सूचनाएँ ब्राउज़र या ऐप में बंद करें। कुछ भी पूछना हो तो ऊपर दिए संपर्क पर लिखें।',
      '## बच्चे',
      'किसान मित्र कृषि उपज का व्यापार करने वाले वयस्कों के लिए है। 18 वर्ष से कम आयु में पंजीकरण न करें।',
      '## बदलाव',
      'जब यह सूचना किसी महत्वपूर्ण तरह से बदलेगी, हम आपसे उसे फिर पढ़कर स्वीकार करने को कहेंगे।',
    ],
  },
  mr: {
    title: 'गोपनीयता सूचना',
    body: [
      '## आम्ही कोण आहोत',
      'किसान मित्र हा विद्यार्थ्यांचा प्रकल्प आहे (स्मार्ट इंडिया हॅकाथॉन 2026, समस्या 26132). सध्या तो त्याचे डेव्हलपर चालवतात, नोंदणीकृत कंपनी नाही. संपर्क: GitHub वरील प्रकल्प पानावरील संपर्क पत्ता.',
      '## आम्ही काय ठेवतो आणि का',
      '- **तुमचे खाते:** नाव, फोन नंबर, भूमिका (शेतकरी, खरेदीदार किंवा FPO संचालक), ठिकाण, कंपनी/FPO चे नाव, भाषा. खाते चालवण्यासाठी आणि व्यापारातील लोकांना तुम्हाला दाखवण्यासाठी.',
      '- **तुमचा फोन नंबर** SMS द्वारे (MSG91 मार्फत) पाठवलेल्या एकदा वापरायच्या कोडने तपासला जातो. कोड फक्त किल्लीसह हॅश म्हणून ठेवला जातो आणि काही मिनिटांत संपतो.',
      '- **तुमचा ईमेल पत्ता** (ऐच्छिक, तुम्ही जोडल्यासच): SMS न पोहोचल्यास साइन-इन कोड पाठवण्यासाठी, या सर्व्हरच्या मेल सेवेमार्फत. तुम्ही तो प्रोफाइलमधून काढू शकता.',
      '- **तुमच्या व्यापाराच्या नोंदी:** लॉट (ऐच्छिक फोटोसह), बोली, ऑर्डर, फॉरवर्ड करार, रेटिंग, चॅट संदेश आणि फोटो, तक्रारी, भाव अहवाल आणि अलर्ट. व्यापार चालावा आणि दोन्ही बाजूंकडे नोंद राहावी म्हणून.',
      '- **खरेदीदार आणि FPO संचालक:** PAN, GSTIN, FSSAI किंवा नोंदणी क्रमांक आणि तुम्ही जोडलेली कागदपत्रे, व्यवसायाची पडताळणी करण्यासाठी. ती फक्त तुम्ही आणि प्रशासक पाहू शकतात.',
      '- **आगाऊ भरणा:** रक्कम, ऑर्डर आणि Razorpay चा भरणा संदर्भ. कार्ड, UPI आणि बँक तपशील Razorpay कडे जातात, आमच्याकडे नाही.',
      '- **सुरक्षा नोंदी:** तुमची साइन-इन सत्रे (पत्ता आणि ब्राउझरचे नाव) आणि फसवणूक/गैरवापर तपासण्यासाठी कृतींची नोंद.',
      '- **पुश सूचना:** तुम्ही चालू केल्यास सूचनांसाठी तुमच्या ब्राउझरने दिलेला पत्ता.',
      '## आणखी कोणाला काही माहिती मिळते',
      '- **Anthropic** (Claude मॉडेल): तुम्ही तपासण्यासाठी दिलेला फोटो (पिकाचे आरोग्य, गुणवत्ता) आणि सहाय्यकाला विचारलेले प्रश्न. आम्ही तुमचे नाव किंवा फोन नंबर पाठवत नाही. फोटो आम्ही ठेवत नाही; पीक-आरोग्य निकालाची लहान प्रत तुमच्या इतिहासात राहते.',
      '- **MSG91** (SMS): तुमचा फोन नंबर आणि कोड. **Razorpay**: भरणा विंडोमध्ये तुम्ही भरलेले तपशील. **Open-Meteo** आणि **OpenStreetMap**: हवामानासाठी तुम्ही निवडलेले ठिकाण किंवा निर्देशांक, तुमच्या ब्राउझरमधून पाठवले जातात. **Google Fonts**: तुमचा ब्राउझर फॉन्ट Google कडून घेतो. **होस्टिंग आणि स्टोरेज पुरवठादार** आमच्या वतीने डेटा ठेवतात.',
      '- इतर वापरकर्ते तुमचे नाव, भूमिका, ठिकाण, कंपनी आणि रेटिंग पाहतात. फोन नंबर व्यापार-भागीदाराला ऑर्डर स्वीकारल्यावरच दिसतो.',
      '- आम्ही तुमचा डेटा विकत नाही आणि जाहिरातीसाठी वापरत नाही.',
      '## किती काळ ठेवतो',
      '- सूचना 90 दिवस. साइन-इन सत्रे संपेपर्यंत (नंतर 30 दिवस). सुरक्षा नोंद 365 दिवस.',
      '- ऑर्डर, प्रस्ताव, करार, रेटिंग, तक्रारी आणि भरणा नोंदी तुम्ही गेल्यावरही राहतात कारण दुसरी बाजू त्यांवर अवलंबून असते आणि लेखा नियमांना त्या लागू शकतात. त्यांवर तेव्हाचे तुमचे नाव राहते, पण फोन नंबर, पासवर्ड किंवा कागदपत्रे नाहीत.',
      '- व्यापार-भागीदाराला लिहिलेला चॅट मजकूर खाते हटवल्यानंतर वादांसाठी 365 दिवस त्याच भागीदाराकडे राहतो, मग पुसला जातो. तुम्ही पाठवलेले फोटो लगेच पुसले जातात.',
      '- ओळखपत्रे खाते हटवताच पुसली जातात.',
      '## तुमचे पर्याय',
      '- **तुमचा डेटा पाहा आणि डाउनलोड करा:** प्रोफाइल → "माझा डेटा डाउनलोड करा".',
      '- **दुरुस्त करा:** प्रोफाइल → संपादित करा.',
      '- **खाते हटवा:** प्रोफाइल → खाते हटवा. तुमचे नाव, नंबर, पासवर्ड, कागदपत्रे, अलर्ट आणि सूचना लगेच पुसल्या जातात.',
      '- सूचना ब्राउझरमध्ये किंवा अॅपमध्ये बंद करा. काही विचारायचे असल्यास वरील संपर्कावर लिहा.',
      '## मुले',
      'किसान मित्र शेतमालाचा व्यापार करणाऱ्या प्रौढांसाठी आहे. 18 वर्षांखालील असाल तर नोंदणी करू नका.',
      '## बदल',
      'ही सूचना महत्त्वाच्या प्रकारे बदलली तर आम्ही तुम्हाला ती पुन्हा वाचून स्वीकारायला सांगू.',
    ],
  },
};

/** @type {Record<string, {title: string, body: string[]}>} */
const TERMS = {
  en: {
    title: 'Terms of use',
    body: [
      '## What Kisan Mitra is',
      'A place where farmers, buyers and FPO operators can see prices, list produce, make and accept bids, talk, and record orders. Kisan Mitra is not a party to any sale. It does not buy, sell, store, transport or guarantee anything.',
      '## Your account',
      '- Give true information. Keep your password to yourself. You are responsible for what is done from your account.',
      '- Do not register if you are under 18, and do not make accounts for other people without their knowledge.',
      '## Trading',
      '- A bid you place and an offer you accept are between you and the other person. Agree the price, quantity, quality, pickup and payment with them.',
      '- Prices and forecasts shown are information, not advice, and can be wrong. Grades suggested by the photo check are indicative only.',
      '- Do not post false lots, false bids, or someone else\'s photos or documents. Do not use the chat to harass, threaten or take trades off the platform to avoid our checks.',
      '## Advance payments',
      '- When an order asks for an advance, you pay it through Razorpay. Razorpay, not Kisan Mitra, holds and moves the money. At present the payment feature runs in test mode only and moves no real money.',
      '- Refunds and payouts are not handled by this software; contact us about a disputed payment.',
      '## What we may do',
      '- Suspend or close an account that breaks these terms or harms others, and remove content that does so.',
      '- Change or stop the service. This is a student project, provided as it is, without a promise that it will always work or be available.',
      '## Liability',
      'As far as the law allows, the developers are not liable for losses from trades made through the service, from wrong prices, or from the service being unavailable. Nothing here limits rights you cannot give up by law.',
      '## Disputes and law',
      'Use the Grievances page first. These terms are meant to follow the laws of India; the courts of India decide any dispute that cannot be settled. A lawyer has not yet reviewed this text.',
    ],
  },
  hi: {
    title: 'उपयोग की शर्तें',
    body: [
      '## किसान मित्र क्या है',
      'ऐसी जगह जहाँ किसान, खरीदार और FPO संचालक भाव देख सकते हैं, उपज सूचीबद्ध कर सकते हैं, बोली लगा और स्वीकार कर सकते हैं, बात कर सकते हैं और ऑर्डर दर्ज कर सकते हैं। किसान मित्र किसी बिक्री का पक्ष नहीं है। यह कुछ खरीदता, बेचता, रखता, ढोता या गारंटी नहीं देता।',
      '## आपका खाता',
      '- सही जानकारी दें। पासवर्ड अपने पास रखें। आपके खाते से जो होता है उसकी ज़िम्मेदारी आपकी है।',
      '- 18 वर्ष से कम आयु में पंजीकरण न करें, और दूसरों की जानकारी के बिना उनके खाते न बनाएँ।',
      '## व्यापार',
      '- आपकी लगाई बोली और स्वीकार किया प्रस्ताव आपके और दूसरे व्यक्ति के बीच है। भाव, मात्रा, गुणवत्ता, उठान और भुगतान उसी से तय करें।',
      '- दिखाए गए भाव और पूर्वानुमान जानकारी हैं, सलाह नहीं, और ग़लत हो सकते हैं। फ़ोटो जाँच से सुझाए ग्रेड केवल संकेत हैं।',
      '- झूठे लॉट, झूठी बोली, या किसी और के फ़ोटो/दस्तावेज़ न डालें। चैट का उपयोग परेशान करने, धमकाने, या हमारी जाँच से बचने के लिए व्यापार प्लेटफ़ॉर्म से बाहर ले जाने में न करें।',
      '## अग्रिम भुगतान',
      '- जब ऑर्डर अग्रिम माँगे, आप उसे Razorpay से चुकाते हैं। पैसा Razorpay रखता और भेजता है, किसान मित्र नहीं। अभी भुगतान सुविधा केवल टेस्ट मोड में है और असली पैसा नहीं जाता।',
      '- रिफ़ंड और भुगतान इस सॉफ़्टवेयर से नहीं होते; विवादित भुगतान के लिए हमसे संपर्क करें।',
      '## हम क्या कर सकते हैं',
      '- इन शर्तों को तोड़ने या दूसरों को नुकसान पहुँचाने वाले खाते को निलंबित या बंद करना, और ऐसी सामग्री हटाना।',
      '- सेवा बदलना या बंद करना। यह छात्र परियोजना है, जैसी है वैसी दी जाती है, हमेशा चलने या उपलब्ध रहने का वादा नहीं।',
      '## ज़िम्मेदारी',
      'क़ानून जितनी अनुमति दे, डेवलपर सेवा से हुए व्यापार के नुकसान, ग़लत भाव, या सेवा उपलब्ध न होने के लिए ज़िम्मेदार नहीं हैं। यहाँ कुछ भी वे अधिकार नहीं छीनता जो क़ानून से छोड़े नहीं जा सकते।',
      '## विवाद और क़ानून',
      'पहले शिकायत पृष्ठ का उपयोग करें। ये शर्तें भारत के क़ानूनों के अनुसार हों, ऐसा उद्देश्य है; जो विवाद सुलझ न सके उसे भारत की अदालतें तय करेंगी। इस पाठ को अभी किसी वकील ने नहीं देखा है।',
    ],
  },
  mr: {
    title: 'वापराच्या अटी',
    body: [
      '## किसान मित्र म्हणजे काय',
      'अशी जागा जिथे शेतकरी, खरेदीदार आणि FPO संचालक भाव पाहू शकतात, माल नोंदवू शकतात, बोली लावू आणि स्वीकारू शकतात, बोलू शकतात आणि ऑर्डर नोंदवू शकतात. किसान मित्र कोणत्याही विक्रीचा पक्ष नाही. तो काही खरेदी, विक्री, साठवण, वाहतूक करत नाही किंवा हमी देत नाही.',
      '## तुमचे खाते',
      '- खरी माहिती द्या. पासवर्ड स्वतःजवळ ठेवा. तुमच्या खात्यातून जे घडते त्याची जबाबदारी तुमची.',
      '- 18 वर्षांखालील असाल तर नोंदणी करू नका, आणि इतरांच्या नकळत त्यांची खाती बनवू नका.',
      '## व्यापार',
      '- तुम्ही लावलेली बोली आणि स्वीकारलेला प्रस्ताव तुमच्यात आणि दुसऱ्या व्यक्तीत आहे. भाव, प्रमाण, दर्जा, उचल आणि भरणा त्याच्याशी ठरवा.',
      '- दाखवलेले भाव आणि अंदाज माहिती आहेत, सल्ला नाही, आणि चुकीचे असू शकतात. फोटो तपासणीने सुचवलेले ग्रेड फक्त सूचक आहेत.',
      '- खोटे लॉट, खोट्या बोली, किंवा दुसऱ्याचे फोटो/कागदपत्रे टाकू नका. चॅटचा वापर त्रास देण्यासाठी, धमकावण्यासाठी, किंवा आमच्या तपासण्या टाळून व्यापार प्लॅटफॉर्मबाहेर नेण्यासाठी करू नका.',
      '## आगाऊ भरणा',
      '- ऑर्डरला आगाऊ रक्कम लागल्यास तुम्ही ती Razorpay मार्फत भरता. पैसे Razorpay ठेवते आणि हलवते, किसान मित्र नाही. सध्या भरणा सुविधा फक्त चाचणी मोडमध्ये आहे आणि खरे पैसे हलत नाहीत.',
      '- परतावे आणि अदायगी या सॉफ्टवेअरकडून होत नाहीत; वादग्रस्त भरण्यासाठी आमच्याशी संपर्क साधा.',
      '## आम्ही काय करू शकतो',
      '- या अटी मोडणाऱ्या किंवा इतरांना हानी पोहोचवणाऱ्या खात्याला निलंबित किंवा बंद करणे, आणि अशी सामग्री काढणे.',
      '- सेवा बदलणे किंवा थांबवणे. हा विद्यार्थी प्रकल्प आहे, जसा आहे तसा दिला जातो, नेहमी चालेल किंवा उपलब्ध राहील असे वचन नाही.',
      '## जबाबदारी',
      'कायद्याने जितकी परवानगी असेल तितके, डेव्हलपर सेवेतून झालेल्या व्यापारातील नुकसान, चुकीचे भाव, किंवा सेवा उपलब्ध नसणे यासाठी जबाबदार नाहीत. येथे काहीही कायद्याने सोडता न येणारे हक्क काढून घेत नाही.',
      '## वाद आणि कायदा',
      'आधी तक्रार पान वापरा. या अटी भारताच्या कायद्यांनुसार असाव्यात असा हेतू आहे; न सुटणारा वाद भारतातील न्यायालये ठरवतील. या मजकुराची अजून कोणत्याही वकिलाने तपासणी केलेली नाही.',
    ],
  },
};

const DRAFT_NOTE = 'Draft: written by the developers in English and not yet reviewed by a lawyer. The texts in the other five languages are machine-assisted translations that no native speaker has checked.';

/** Minimal, safe formatting: "## heading", "- item", **bold**; everything is escaped first. */
function format(lines) {
  const inline = (s) => esc(s).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
  const out = [];
  let list = false;
  for (const line of lines) {
    if (line.startsWith('- ')) {
      if (!list) { out.push('<ul class="list-disc pl-5 space-y-1.5 text-sm">'); list = true; }
      out.push(`<li>${inline(line.slice(2))}</li>`);
      continue;
    }
    if (list) { out.push('</ul>'); list = false; }
    if (line.startsWith('## ')) out.push(`<h2 class="font-display font-extrabold text-lg mt-5 mb-1.5">${inline(line.slice(3))}</h2>`);
    else out.push(`<p class="text-sm">${inline(line)}</p>`);
  }
  if (list) out.push('</ul>');
  return out.join('');
}

function page(texts) {
  const text = texts[currentLangCode()] || texts.en;
  const html = pageWrap(`
    <div class="px-4 md:px-6 pt-6 pb-10 max-w-3xl mx-auto">
      <a href="#/" class="text-xs font-bold text-primary">← ${t('Back')}</a>
      <h1 class="font-display text-2xl md:text-3xl font-extrabold mt-2">${esc(text.title)}</h1>
      <div class="card p-3 mt-3 text-xs bg-accent-light text-accent-foreground font-semibold">${t('Draft: written by the developers in English and not yet reviewed by a lawyer. The texts in the other five languages are machine-assisted translations that no native speaker has checked.')}</div>
      <div class="mt-3 space-y-2 leading-relaxed">${format(text.body)}</div>
    </div>`);
  return { html };
}

for (const [code, texts] of Object.entries({ bn: BN, te: TE, ta: TA })) { PRIVACY[code] = texts.PRIVACY; TERMS[code] = texts.TERMS; }

export const renderPrivacy = () => page(PRIVACY);
export const renderTerms = () => page(TERMS);
export const LEGAL_TEXT = { privacy: PRIVACY, terms: TERMS, draftNote: DRAFT_NOTE };
