# Coverage: what exists and what is open

Every public body publishes the same kinds of records on a handful of vendor platforms. One connector per **platform** covers every
agency that uses it (the base URL is an input); one connector per **state or county** is only needed where an agency runs its own
system. Pick a row marked **open**, run `python3 tools/new_connector.py`, and open a pull request. See [CONTRIBUTING.md](../CONTRIBUTING.md).

## Shipped

| Connector | Covers | Notes |
|---|---|---|
| `us/boarddocs` | Any school or public body on BoardDocs: agendas, attachments, minutes | `site` and `committee` are inputs |
| `us/diligent-community` | Any body on Diligent Community: meeting schedule and document list | `base_url` is an input |
| `oh/educator-core` | Ohio licensure profile, credentials, assignments, discipline status | by state educator ID |
| `us/courtlistener` | Federal court dockets, opinions, oral arguments, judges | search query and mode are inputs; needs a free API token |
| `us/rdap` | Domain and IP registration records | a domain or IP is the input |
| `us/irs-eo-bmf` | Tax-exempt organizations (EIN, address, classification, reported amounts) | a state and name fragments are inputs |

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
