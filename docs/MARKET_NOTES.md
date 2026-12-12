# ShopFloor Voice: Market Notes (pitch research)

Method: pages fetched directly during one research session in 2026. No search engine was available, so sources are limited to pages I could open. Each fact below was read on the cited page. Anything I could not read is in section 5 and must stay out of the deck.

## 1. MSME manufacturing scale and Tamil Nadu

1. **India has about 57.0 million Udyam-registered MSMEs.** The Udyam portal (Ministry of MSME) shows 5,70,19,773 registrations: 5,63,84,185 micro, 5,47,543 small, 42,173 medium. Employment recorded is 38.9 crore (about 389 million) persons. Including the informal-micro Udyam Assist Platform, the total is 10,38,91,879 enterprises and 46.0 crore employment. This is a live counter, so quote it as "as of [date you check it]". These counts cover all MSMEs (services and trading included), not manufacturing only.
   Source: https://udyamregistration.gov.in/ (live dashboard, read 2026)

2. **The MSME definition changed on 1 April 2025.** Micro: investment up to ₹2.5 crore, turnover up to ₹10 crore. Small: up to ₹25 crore and ₹100 crore. Medium: up to ₹125 crore and ₹500 crore. The previous limits were ₹1/10/50 crore investment and ₹5/50/250 crore turnover. Useful for defining "small factory" on a slide.
   Source: https://udyamregistration.gov.in/ (same page, definition table, 2025 revision)

3. **Tamil Nadu has more than 4.6 million MSMEs, the third largest number in India.** Stated by the state MSME Minister on the department's official site, which lists automobile and EV components, textiles, leather, pharmaceuticals and food processing as key sectors. It names Kanchipuram, Coimbatore and Ambur as flagship export clusters. Note this is a ministerial statement without a cited survey year.
   Source: https://www.msmeonline.tn.gov.in/ (Dept. of MSME, Govt. of Tamil Nadu, minister's message, read 2026)

4. **The Tamil Nadu MSME department runs state schemes and offers a single-window route** for approvals, capital assistance, technology upgrade and quality certification. It lists NEEDS, UYEGP, AABCS, TWEES and other schemes. This supports a go-to-market angle through District Industries Centres, which the department says exist in every district.
   Source: https://www.msmeonline.tn.gov.in/

## 2. Voice AI and vernacular use in India

Only one point passed a basic check, and its source is secondary.

- **Bhashini** is a Ministry of Electronics and IT project (launched July 2022, under the National Language Translation Mission) that exposes more than 300 pre-trained AI models to partners through open APIs. Examples cited include a voice-command birth and death registration app (Rajasthan) and ONDC's Saarthi multilingual app builder (Sept 2024). It shows that government-backed Indian-language speech and translation infrastructure exists. It does not show factory adoption.
  Source (secondary, cites The Hindu, Economic Times and others): https://en.wikipedia.org/wiki/Bhashini. The official site https://bhashini.gov.in/ returned no readable content, so the numbers were not checked against the primary source.

No sourced figure on vernacular internet share or voice-assistant usage was obtained (see section 5).

## 3. Competitor comparison (official product pages only)

| | What it does | Voice shown on official pages? | Local-language voice troubleshooting shown? |
|---|---|---|---|
| **MaintainX** | Work orders, procedures, preventive and predictive maintenance, parts inventory, AI features, reports in natural language. Pricing from free Basic to Premium $65/user/month (annual). | No voice feature on the pages read. It mentions "natural language" for reporting and "real-time assistance". | Not found. No Indian-language support stated on the pages read. |
| **UpKeep** | Mobile-first CMMS plus safety, learning, IoT sensors. "Nova" AI assistant. Plans from $24/user/month. | Yes. Nova page: technicians can "create work orders, check inventory, look up asset history, and close out jobs just by talking". Homepage also says Nova "turns voice notes into work orders". | Not found. No Tamil or other Indian-language support stated on the pages read. |
| **Fiix** (Rockwell Automation product) | CMMS: work orders, PM scheduling, asset tracking, offline mobile app, QR scan. Free, Basic, Professional and Enterprise plans. | No voice feature on the pages read. | Not found. |

Sources:
- MaintainX: https://www.getmaintainx.com/ and https://www.getmaintainx.com/pricing
- UpKeep: https://upkeep.com/ and https://upkeep.com/nova/
- Fiix: https://fiixsoftware.com/cmms/features/ and https://fiixsoftware.com/pricing/

Safe positioning statement: "Of the three global CMMS vendors we checked, only UpKeep documents hands-free voice on its official pages, and none of the three documents Tamil or other Indian-language guided troubleshooting on the pages we read." Do not say "none support it". The claim is limited to what the pages show, and help centres, release notes or app-store listings were not fully checked. Pricing in USD per user also contrasts with a small Tamil Nadu workshop, but I did not source any Indian-price comparison.

Indian alternatives: none checked. Do not claim a gap versus Indian vendors.

## 4. How to use these in the pitch
- Scale: "57 million Udyam-registered MSMEs" (with date accessed) and "Tamil Nadu: 4.6 million+ MSMEs, third in India" (attribute to TN MSME Dept).
- Targeting: use the new definition table to define a "small factory".
- Competitor slide: use the table wording above, with the limitation attached.

## 5. NOT verified: do not use in the deck
- Any India or Tamil Nadu **market size** (CMMS, maintenance software, or voice AI) in ₹ or $.
- Any **downtime cost** figure, or any % of MSMEs that use paper or spreadsheets for maintenance. UpKeep's page quotes "54% of small and mid-sized plants track production on paper or in spreadsheets" and attributes it to IoT Analytics. That is a vendor-quoted secondary claim about production tracking (not maintenance) and is not specific to India. The IoT Analytics source was not read.
- UpKeep's McDonald's "50% less downtime" case study. It concerns restaurants and is a vendor claim.
- **Number of manufacturing MSMEs** (as opposed to all MSMEs), Tamil Nadu manufacturing MSME count, and MSME share of GDP, exports or manufacturing output. The MSME Annual Report PDF URL I tried returned 404, so no annual-report figure was read.
- **Coimbatore as a pump, motor or foundry cluster**, or any cluster-level unit counts. The state page names Coimbatore only as an export cluster. Kanchipuram (silk) and Ambur (leather) are not obvious metal-machinery targets.
- **Tamil-language or vernacular internet user share**, voice search share, smartphone penetration among factory workers, or literacy of shopfloor staff. No IAMAI/Kantar, TRAI or NASSCOM report could be opened.
- CII, NASSCOM, IFC and World Bank statistics. None were reached.
- Any statement that MaintainX, UpKeep or Fiix lacks Indian-language support, India presence or India pricing (only absence on pages read).
- Bhashini figures beyond the secondary summary above, including Tamil speech-recognition accuracy.
- Anything about ShopFloor Voice's own accuracy or latency should come from `var/eval.json` and `var/eval-gemini.json` in this repo, not from this file.

## 6. Suggested next checks (if time allows)
1. Open the Ministry of MSME Annual Report from https://msme.gov.in/ (correct URL needed) for manufacturing-only counts.
2. Find the IAMAI-Kantar "Internet in India" report for the regional-language user share.
3. Check Bhashini's official site for the model and language counts.
4. Check each vendor's help centre for supported app languages.
