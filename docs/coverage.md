# Coverage: what exists and what is open

Every public body publishes the same kinds of records on a handful of vendor platforms. One connector per **platform** covers every
agency that uses it (the base URL is an input); one connector per **state or county** is only needed where an agency runs its own
system. Pick a row marked **open**, run `python3 tools/new_connector.py`, and open a pull request. See [CONTRIBUTING.md](../CONTRIBUTING.md).

## Shipped

| Connector | Covers | Notes |
|---|---|---|
| `us/boarddocs` | Any school or public body on BoardDocs: agendas, attachments, minutes | `site` and `committee` are inputs. Pay lines in the personnel lists are read into `pay_event` facts for people the case holds (`pay`: known, all or no); when BoardDocs' printed agenda is empty the agenda is read item by item |
| `us/diligent-community` | Any body on Diligent Community: meeting schedule and document list | `base_url` is an input |
| `oh/educator-core` | Ohio licensure profile, credentials, assignments, discipline status | by state educator ID |
| `us/courtlistener` | Federal court dockets, opinions, oral arguments, judges | search query and mode are inputs; needs a free API token |
| `us/rdap` | Domain and IP registration records | a domain or IP is the input |
| `us/irs-eo-bmf` | Tax-exempt organizations (EIN, address, classification, reported amounts) | a state and name fragments are inputs |
| `us/charityapi` | The same IRS tax-exempt data through the CharityAPI.org API (needs a key): name search or EIN lookup, files only what is new or different from the case | an API key, names and/or EINs; interchangeable with `us/irs-eo-bmf` |
| `us/irs-auto-revocation` | Organizations whose tax exemption was automatically revoked (revocation, posting and reinstatement dates) | EINs and/or names; files only what is new or different |
| `us/propublica-nonprofits` | Form 990 filings: revenue, expenses, assets, officer pay | search or EIN; no key |
| `us/usaspending` | Federal contracts and grants by recipient | recipient name, years |
| `us/sec-edgar` | SEC filings by company | not yet verified live (needs a contact User-Agent) |
| `us/fec` | Federal candidates, committees, contributions | free `FEC_API_KEY` |
| `us/legistar` | Granicus city/county meetings, matters, per-member votes | `client` is an input; some clients need a token |
| `us/civicclerk` | Meetings with agenda and minutes files | `site` is an input |
| `us/arcgis-features` | County GIS parcel, owner, permit layers | layer address and a where/owner/address filter |
| `us/socrata` | Open-data portals (checkbook, payroll, contracts) | domain and dataset |

### Captured by hand (manual connectors)
These need a person (login, CAPTCHA, fee or a form that bars automated use). Each gives exact steps and an upload that goes through the dropbox: `oh/sos-business-search`, `oh/sos-campaign-finance`, `oh/ethics-financial-disclosure`, `oh/auditor-of-state-audit-search`, `oh/checkbook`, `oh/montgomery-clerk-of-courts`, `oh/elicense-lookup`, `oh/attorney-registration`, `oh/voter-lookup` (restricted), `us/county-court-docket`, `us/county-recorder-deeds`, `us/county-auditor-property`, `us/pacer-docket`, `us/records-request-portal`, `us/web-page-capture`, `us/social-profile-capture`.

## Open: platforms (one connector covers many agencies)

| Platform | Typical records | Status |
|---|---|---|
| Granicus / Legistar (city and county councils) | agendas, minutes, votes, legislation | open |
| CivicClerk, CivicPlus Agenda Center | agendas and minutes | open |
| Municode, American Legal (ordinances) | codes and amendments | open |
| OpenGov, Checkbook / state transparency portals | spending, contracts, payroll | open |
| NextRequest, GovQA, JustFOIA (records-request portals) | request status and released documents | open |
| Tyler Odyssey / eCourts-style docket portals | case numbers, parties, filings | open; check each portal's terms |
| County auditor / assessor / recorder (many vendors) | property owner, transfers, deeds | open |
| Secretary of state business filings | entities, officers, registered agents | open |
| State campaign-finance portals | contributions and expenditures | open |
| State educator, nurse, attorney, contractor licence lookups | licence status and discipline | open (Ohio educators shipped) |
| Voter file by public request | registration cross-checks | open; **restricted** (use limits in many states) |

## Open: states

Copy the Ohio layout (`connectors/oh/`) as `connectors/<state>/`. Statewide sources worth a connector in each state: educator
licensing, business filings, campaign finance, the state's open-checkbook portal, and the state records-request law summary (put
the statute and response deadline in the connector's `terms_note`).

| State | Shipped | Open |
|---|---|---|
| OH | educator licensure | business filings, campaign finance, checkbook |
| all others | none | all of the above: **claim one by opening an issue** |

## What a good connector does

- Reads only what the agency itself publishes; no logins, no bypassing access controls, no scraping behind a paywall.
- Keeps the birth year (never the full date) when published (it separates same-name people) and drops SSNs and contact details.
- Spaces requests (1 per second at most), identifies itself, and declares `polling` so a config cannot hammer the source.
- Ships a synthetic offline fixture; tests never touch the network.
- Marks anything with legal use limits `restricted` and says why in `terms_note`.
