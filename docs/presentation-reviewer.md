# Canopy presentation at defense reviewer

**ELEC4 · CS-26**  
**Tree Planting Program Monitoring and Survival Rate Report**  
Taglish reviewer para sa buong grupo. Gamitin ito kasama ng [presentation outline](presentation.md).

## 1. One-minute introduction

> Good day. Ang Canopy ay isang web system para subaybayan ang mga puno mula planting hanggang sa mga susunod na inspection. Ang Admin ang nagse-set up ng sites at planting batches at nag-a-assign ng Field Monitors. Ang monitors naman ang nagre-record ng alive at dead counts sa assigned sites nila. Sa report, isang inspection lang ang kinukuha sa bawat batch para sa napiling petsa. Dahil dito, hindi nadodoble ang bilang kapag ilang beses nang nabisita ang isang batch. Nakikita rin kung alin ang wala pang inspection, kailan ang next visit, at alin ang mababa ang survival rate. Puwedeng i-review ang results sa dashboard o i-download bilang CSV.

**Closing line**

> Nasusundan ng Canopy ang bawat reported count mula sa planting batch at inspection record hanggang sa survival report, kasama ang access controls at audit history kapag may correction.

## 2. Mga terminong dapat alam ng lahat

| Term | Paliwanag |
| --- | --- |
| Planting site | Lokasyon, may municipality at barangay, na maaaring i-assign sa isang Field Monitor. |
| Planting batch | Grupo ng seedlings sa isang site na may species, planting date, at original planted count. Isang site ang maaaring magkaroon ng maraming batches. |
| Inspection o visit | Obserbasyon sa isang batch sa isang date. Kasama ang alive, dead, reporter, at optional notes o photo. |
| Unaccounted | `planted − alive − dead`. Ito ang bahagi na hindi naitala bilang buhay o patay sa inspection. |
| Survival rate ng batch | `alive ÷ original planted × 100`, gamit ang latest eligible visit kapag nasa report. |
| Program survival rate | `total alive ÷ total original planted sa monitored batches × 100`. Weighted ito ayon sa batch size. |
| Monitoring coverage | `bilang ng monitored batches ÷ bilang ng eligible batches × 100`, sa parehong scope at cutoff. |
| As-of date | Kasama ang batches na naitanim sa araw na iyon o mas maaga. Bawat batch ay gumagamit ng latest visit na nasa cutoff o mas maaga. |
| Follow-up | Next inspection due date mula sa latest visit, o planting date kung wala pang visit, plus ang effective interval. |

### Computation na puwedeng isulat sa board

| Batch | Planted | Alive | Dead | Unaccounted | Batch survival |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 100 | 80 | 15 | 5 | 80% |
| B | 50 | 10 | 35 | 5 | 20% |
| C, wala pang visit | 50 | — | — | — | N/A |

- **Total planted** sa scope ay `100 + 50 + 50 = 200`.
- **Program survival** ay `(80 + 10) ÷ (100 + 50) × 100 = 60%`.
- **Coverage** ay `2 ÷ 3 × 100 = 66.67%`.
- Ang simpleng average na `(80% + 20%) ÷ 2 = 50%` ay nagbibigay ng pantay na bigat sa magkaibang laki ng batch. Ang weighted rate ang sumasagot kung ilang porsiyento ng original seedlings sa monitored batches ang buhay.
- Kung may later visit si Batch A na 75 alive, magiging `(75 + 10) ÷ 150 × 100 = 56.67%` kapag kasama na iyon sa cutoff. Mananatiling **60%** sa cutoff bago ang later visit.

## 3. Architecture at code map

```mermaid
flowchart LR
    User[Admin o Field Monitor] --> Browser[Browser: HTML, CSS, JavaScript]
    Browser --> Flask[Flask routes at Jinja]
    Flask --> Rules[Validation, assignment scope, reports]
    Flask --> Pipeline[CSV import pipeline]
    Rules --> DB[(SQLite locally o PostgreSQL hosted)]
    Pipeline --> DB
    Flask --> GBIF[GBIF Species API]
```

| Source | Ano ang ipapakita o sasabihin |
| --- | --- |
| [`app.py`](../app.py) | Flask app factory, page routes at JSON API, login at sessions, role checks, CSRF, error responses. |
| [`models/__init__.py`](../models/__init__.py) | SQLAlchemy models, foreign keys, unique constraints, photos at audit records. |
| [`services/rules.py`](../services/rules.py) | Shared validation at record visibility. Dito chine-check ang scope, dates, counts at conflicting visits. |
| [`services/reports.py`](../services/reports.py) | As-of filtering, latest eligible visits, weighted totals, trend at CSV output. |
| [`services/monitoring.py`](../services/monitoring.py) | Effective interval, due date, status, at low-survival threshold. |
| [`pipeline/`](../pipeline/) | Stages ng CSV import. Ang `PipelineStage.execute()` ang nagla-log ng resulta at tumatawag sa `run()` ng bawat stage. |
| [`templates/`](../templates/) at [`static/app.js`](../static/app.js) | Jinja page rendering, form controls, previews, search, filtering at API calls. |
| [`tests/`](../tests/) at [`render.yaml`](../render.yaml) | Regression coverage at hosting configuration. |

**Relationships na puwedeng i-drawing**

- `User (Field Monitor) 1 → maraming Site`. Optional ang assignment sa site. Isang monitor lang ang kasalukuyang assignment ng bawat site.
- `Site 1 → maraming Batch → maraming Visit`. May isang batch at isang reporting user ang bawat visit. Unique ang pares na `(batch_id, visited_on)`.
- Ang visit ay maaaring magkaroon ng maraming `InspectionEdit` rows at hanggang isang `FieldPhoto`. Optional photos din ang site at batch. Sinisiguro ng database na iisa lang ang parent ng bawat photo.
- Ang user ay maaaring magkaroon ng maraming `LoginSession` at hanggang isang current `AccountRecovery` record.

### Course topics na madaling ipakita sa code

| Topic | Example |
| --- | --- |
| Variables, types, arithmetic, functions | `counts()` at `percentage()` sa rules at reports. |
| Selection, loops at sets | `api_records()` para sa request/resource branching. `Clean.run()` gumagamit ng set para matandaan ang batch/date pairs na nakita na. |
| File I/O at exceptions | `Acquire.run()` nagbabasa ng UTF-8 CSV. `RuleError` nagbibigay ng readable validation errors. |
| Recursion | `totals()` nag-a-aggregate mula sa listahan ng batch records paakyat sa site, barangay at municipality. |
| Classes at constructors | `ImportContext` may sariling actor at logs para sa bawat import run. |
| Encapsulation, inheritance at polymorphism | Ang `PipelineStage` ang base class. Ang `_context` ay internal by convention at ang `__name` ay name-mangled. Pare-pareho ang call na `execute()`, iba-iba ang overridden `run()` sa bawat stage. |

## 4. Roles, workflow, at monitoring rules

| Gawain | Admin | Field Monitor |
| --- | --- | --- |
| View sites, batches, visits at reports | Buong program | Assigned sites lang |
| Create o manage site at batch, assign staff | Oo | Walang access |
| Record inspection at import CSV | Oo | Oo, sa assigned sites |
| Correct o delete inspection | Oo. May reason sa correction at Admin-only edit history | Walang access |
| Manage monitor accounts at program settings | Oo | May self-service sa sariling account |
| Photos | Manage authorized records | Makakakita sa assigned site. Makakapag-manage ng photo ng sariling visit habang may access sa record. |

- **My Account** ay para sa Field Monitor. Kailangan ang current password para sa username change, password change, at recovery-code generation. Ipinapakita ang bagong code pagkatapos i-generate at hash ang nasa database. Napapalitan ang lumang code kapag nag-generate ng bago. One-time ang code at nagagamit sa **Forgot password?**. Password change o reset ang nagre-revoke ng active sessions at lumang recovery code. Kung walang code, puwedeng humingi ang monitor ng Admin reset.
- **Schedule** ay may default na **30 days**. Puwedeng i-override sa batch. Gamit ang Asia/Manila date, **Overdue** kapag lampas sa due date, **Due Today** sa mismong date, **Due Soon** sa susunod na 1–7 days, at **Scheduled** kapag higit sa 7 days pa.
- **Low survival** ang monitored batch na mas mababa sa configured threshold, default **70%**. Ang eksaktong **70%** ay hindi flagged sa default. Sa historical report, ang latest eligible observation ang ginagamit, kasama ang kasalukuyang program threshold. Ang dashboard follow-up panel ay para sa current schedule.

## 5. Data pipeline at API

| Stage | Ano ang ginagawa |
| --- | --- |
| **Acquire** | Nagbabasa ng UTF-8 CSV, chine-check ang headers, at nilalagyan ng line number ang rows. |
| **Validate** | Vine-verify ang batch access, date at counts gamit ang parehong rules ng API. |
| **Clean** | Inaalis ang repeat na batch/date sa parehong file at inaayos ang whitespace sa notes. |
| **Process** | Ginagawang `Visit` objects ang valid rows at kinukuwenta ang survival. |
| **Store** | Sine-save ang valid visits. May savepoint bawat insert para ma-reject ang conflicting row habang nagpapatuloy ang ibang valid rows. |
| **Serve / Visualize** | Gumagawa ng scoped summary. May run log na may record counts, rejection reasons, at execution time. |

**Required CSV columns** ang `batch_id`, `visited_on`, `alive`, `dead`. Optional ang `notes`. Limit ay **5,000 rows** bawat file at **2 MB** bawat import request. I-check ang tunay na batch ID bago gumamit ng sample CSV. Ang optional species lookup sa batch form ay hiwalay sa CSV import. [Pipeline guide](pipeline.md)

| Endpoint | Puwedeng ipakita |
| --- | --- |
| `GET /api/sites` | JSON list na naka-filter ayon sa role at assignment |
| `POST /api/visits` | Pagsave ng validated inspection |
| `GET /api/survival-reports` | JSON report na may `as_of`, `site_id`, at `species` filters |
| `GET /api/survival-reports/export.csv` | CSV mula sa parehong report logic |
| `POST /api/pipeline-runs` | Multipart CSV import |
| `GET /api/species?q=Pterocarpus` | GBIF candidates |

**Status codes na dapat kabisado** · `200` read o update, `201` created, `204` deleted, `400` validation error, `401` sign-in required, `403` forbidden o CSRF failure, `404` missing o out of scope, `409` conflict, `503` temporary service issue. Ang authenticated API write ay gumagamit ng session cookie at CSRF token. [API samples](api.http)

## 6. Suggested demo at hatian ng grupo

| Oras | Presenter | Sasabihin at ipapakita |
| --- | --- | --- |
| 0:00–1:30 | A | Problem, target users, at sample computation. |
| 1:30–3:00 | B | Architecture, relationships, role boundaries, at course topics. |
| 3:00–8:00 | C | Admin setup → Field Monitor inspection → report at CSV. |
| 8:00–10:00 | D | Pipeline, automated tests, at baseline comparison. |
| 10:00–13:00 | A o B | Deployment status, limitations, Git contributions, at closing. |

Puwedeng pagsamahin ang roles kung maramihan ang section ng isang speaker. Palitan ang A–D ng actual names, at sabihin lang ang Git contributions na may maipapakitang commit o PR. Maglaan ng 5–10 minuto para sa panel questions kung payag ang schedule.

### Live demo click-by-click

1. **Admin → User accounts**. Gumawa ng demo Field Monitor. Piliin ang **Create a site for this monitor** para makita ang preselected assignment. Gumamit ng hiwalay na demo data at gumamit ng unique name para madaling hanapin muli.
2. **Saved site → Add planting batch**. Enter `100` planted at planting date na on or before sa inspection date. Halimbawa, common name na **Narra**, scientific name na **Pterocarpus indicus**. Ipakita ang GBIF search. Kapag unavailable, ituloy ang manual entry.
3. **Field Monitor → assigned site → Record inspection**. Mag-enter muna ng `80 alive`, `21 dead`. Sabihin na `101 > 100`, kaya dapat ma-reject. Itama sa `80 alive`, `15 dead`. Kapag na-save, ipakita ang `5 unaccounted` at `80.00% survival`. Puwedeng mag-attach ng labeled sample photo.
4. **View survival report**. Basahin ang active as-of date, site at species. Buksan ang **Download CSV** at ituro ang parehong counts at rate. Para sa historical example, ilipat ang cutoff bago ang unang visit habang eligible pa ang batch. Ipakita ang `N/A` at ang batch na naghihintay ng inspection.
5. **Follow-up**. Ipakita ang due date. Kung may extra time, bumalik bilang Admin, mag-correct ng count with a reason, at buksan ang **Inspection edit history**. Ipakita kung paano nagbabago ang report sa parehong cutoff.
6. **Import pipeline → Latest run**. Gamitin ang sample download bilang template. Magpakita ng pre-tested mixed run na may valid row at duplicate o invalid row. Ipakita ang line number at reason sa rejected entries.
7. **Before and after → `/compare`**. Ipakita ang two validation cases na hindi nahuli ng initial baseline. Tapusin sa test evidence at verified deployment status.

**Practice CSV para sa mixed result**

```csv
batch_id,visited_on,alive,dead,notes
BATCH_ID,YYYY-MM-DD,80,15,Valid rehearsal row
BATCH_ID,YYYY-MM-DD,80,15,Repeated date in the same file
BATCH_ID,YYYY-MM-DD,80,21,Combined count exceeds 100
```

Palitan ang `BATCH_ID` ng ID ng **100-seedling demo batch**. Sa unang dalawang rows, gamitin ang parehong valid date na wala pang saved visit. Sa ikatlong row, gumamit ng ibang valid date na wala pang saved visit. Ang expected result ay **1 accepted at 2 rejected**. Ihanda ito sa demo batch na hiwalay sa inspection na isi-save sa Step 3.

### Rehearsal checklist

- Subukan nang buo ang demo minsan gamit ang dalawang browser profiles o private windows para malinaw kung aling role ang naka-sign in. Itago ang passwords, recovery codes, at database connection string sa screen share.
- Ihanda ang batch ID, dates, valid CSV, at sample photo. Kapag repeat ang demo, gumamit ng unoccupied visit date o bagong demo batch para hindi dumaan sa unintended duplicate conflict.
- Kung gagamit ng live Render URL, i-test ang `/health` at dalawang role bago ang presentation. Ihanda ang local instance at [desktop/phone screenshots](../static/evidence/usability/) bilang fallback.
- Magtalaga ng sasagot sa formulas, roles/security, pipeline, at deployment. Ipa-practice sa lahat ang 30-second walkthrough ng sarili nilang actual contribution.

## 7. Mga posibleng tanong ng panel at sagot

### Problem, data, at reports

**1. Ano ang main problem na sinosolve ninyo?**  
Kapag maraming visits sa iisang batch, maling bilang ang lalabas kung basta ia-add lahat ng observations. Sine-save namin ang history, tapos latest eligible visit per batch ang ginagamit sa as-of report. Nakikita rin kung saan may kulang sa monitoring o follow-up.

**2. Bakit may site, batch, at visit?**  
Ang site ay lugar. Ang batch ay planting group sa lugar na iyon. Ang visit ay isang observation sa batch. Puwedeng magkaiba ang species, planting date, at inspection history ng mga batch sa parehong site.

**3. Ano ang difference ng dead at unaccounted?**  
Dead ang confirmed na patay. Unaccounted ang remainder na walang confirmed alive o dead status sa inspection. Sa 100 planted, 80 alive at 15 dead, may 5 unaccounted.

**4. Bakit original planted ang denominator at hindi `alive + dead`?**  
Sinusukat ang survival mula sa original planting cohort. Sa `80 alive`, `15 dead`, at `5 unaccounted`, `80 ÷ 100 = 80%`. Ang `80 ÷ 95` ay rate sa seedlings na may confirmed status lang at ibang tanong ang sinasagot.

**5. Bakit weighted ang program rate?**  
Magkakaiba ang batch sizes. Para sa 80 buhay sa 100 at 10 buhay sa 50, ang program rate ay `90 ÷ 150 = 60%`. Bawat original seedling sa monitored batches ay pantay ang ambag sa denominator.

**6. Ano ang lalabas kung wala pang inspections?**  
Makikita pa rin ang eligible planted batches. Walang survival rate kaya `N/A` ang display. Zero ang coverage kung may eligible batches pero walang monitored batch. `N/A` din ang coverage kung walang eligible batch.

**7. Paano ang backdated inspection o dalawang observation sa iisang batch?**  
Observation date ang basehan. Halimbawa, observation noong March 1 ang latest para sa cutoff na March 10 kahit mas huling na-encode ang February 15. Isang visit per batch per date ang supported. Admin correction ang gamitin kung mali ang existing count.

**8. Puwede bang tumaas ang reported survival sa susunod na inspection?**  
Oo. Maaaring dati ay mataas ang unaccounted count tapos mas marami ang nahanap, o may correction sa field counts. Ang ini-enforce ay valid ang bawat observation sa original batch size. May history para masuri ang pagbabago.

**9. Bakit magkaiba ang follow-up at low-survival alert?**  
Follow-up ang schedule batay sa last inspection at interval. Low-survival alert ang performance signal batay sa life count at threshold. Puwedeng scheduled pa ang isang batch pero flagged na ang survival niya.

**10. Historical ba pati program threshold at due status?**  
Sa as-of report, historical ang pagpili ng observation. Kasalukuyang threshold ang ginagamit sa flag. Ang follow-up due status ay para sa current schedule. Kung kailangan ang historical settings, kailangan ng versioned settings bilang karagdagang feature.

### Validation, roles, at security

**11. Paano ninyo napatunayang bawal ang `80 alive + 21 dead` sa batch na 100?**  
May inline feedback sa browser at shared server-side `counts()` rule. API at CSV import parehong gumagamit ng rule. Subok din ang boundary na eksaktong 100 at ang zero alive. Mahalaga ang backend check dahil puwedeng dumiretso sa API ang client.

**12. Ano kung palitan ng monitor ang site ID sa URL?**  
Flask ang nagche-check ng role at SQLAlchemy query na naka-scope sa assignments. Out-of-scope ang record at `404` ang response. Admin-only pages gaya ng User accounts ay may `403` para sa signed-in monitor.

**13. Ano ang authentication vs. authorization?**  
Authentication ang pag-verify kung sino ang user sa login. Authorization ang pag-check kung puwede niyang basahin o baguhin ang partikular na record sa bawat request.

**14. Paano naka-store ang passwords at sessions?**  
Password hash ang naka-store gamit ang Werkzeug. Ang session ay may random token at ang database ay nag-iingat ng hash ng token at expiration. Ang active sign-in ay hanggang 12 hours. Nagre-revoke ng session ang logout at nagre-revoke ng lahat ng account sessions ang password reset.

**15. Paano ang forgot password? May email?**  
Sa Field Monitor, gumagana ito sa one-time code na na-generate sa My Account habang signed in. Hash lang ang naka-store at nawawala ang code pagkatapos gamitin o palitan. Kapag walang saved code, puwedeng magpa-reset sa Admin. Ang current flow ay walang email delivery.

**16. Para saan ang CSRF token?**  
Nakakatulong itong pigilan ang ibang website na magpadala ng authenticated write sa ngalan ng user. Sa request na nagbabago ng data, vine-verify ng app ang token na kaugnay ng session.

**17. Paano ninyo hinaharap ang SQL injection at XSS?**  
SQLAlchemy expressions na may bound values ang gamit sa normal request queries. Ang Jinja templates ay nag-e-escape ng dynamic text at ang browser code ay naglalagay ng labels bilang text. May Content Security Policy rin. Ilarawan ito bilang protections na ipinatupad at tinest, at limitahan ang claim sa coverage na maipapakita.

**18. Ano kung mali ang saved inspection o gusto nilang mag-delete?**  
Admin puwedeng mag-correct na may required reason. Naka-log ang before/after, editor at timestamp. Dependent records can block deletion, gaya ng site na may batches. Kapag binura ang visit mismo, kasama ang edit history nito, kaya sakop ng history ang retained visits.

**19. Paano sine-secure ang photo?**  
May role at record-scope check sa pagbasa at pag-manage. Vina-validate ang still JPEG, PNG o WebP, may 5 MB file limit, at kino-convert sa WebP para sa storage. May test para sa invalid at oversized files at para sa JPEG orientation at metadata removal.

### Pipeline, external service, testing, at deployment

**20. Anong mangyayari kung dalawang beses i-upload ang CSV?**  
Ang existing visits para sa parehong batch/date ay conflicts. Ang repeat sa loob ng iisang file ay nahuhuli rin ng Clean stage. Ang database unique constraint ang final safeguard, kasama ang protection para sa sabay na writes.

**21. Kapag may invalid row, bakit sine-save pa ang valid rows?**  
Row-level ang validation at rejection reporting. Puwedeng mapakinabangan agad ang tama at itama ang rejected lines. Kapag file-level ang error, gaya ng missing required headers, walang valid rows na maipapasa sa Store.

**22. Ano ang role ng GBIF?**  
Source ito ng optional scientific-name candidates at GBIF identifiers. Ang user pa rin ang pumipili ng candidate. Kapag unavailable, puwedeng manual entry, at tuloy ang CSV import at reports.

**23. Paano ninyo tini-test ang accuracy?**  
Gumagamit kami ng fixtures na may alam na planted, alive at dead counts. Kino-compare ang expected weighted percentage at historical cutoff sa report output, pati ang browser report at downloaded CSV. May tests sa duplicates, permissions at invalid inputs.

**24. Ano ang difference ng baseline at engineered version?**  
Sa parehong 6 validation cases, `4/6` ang initial baseline at `6/6` ang engineered version. Ang dalawang na-miss sa baseline ay fractional input at combined alive/dead na lampas sa original planted. Ang comparison na ito ay validation result. Ang broader workflow ay sakop ng hiwalay na test suite. [Comparison results](comparison-results.txt)

**25. Bakit Flask at SQLAlchemy ang pinili ninyo?**  
Flask ang nagse-serve ng Jinja pages at REST API sa parehong app. SQLAlchemy ang nagma-map ng model relationships at regular queries sa SQLite at PostgreSQL. May database-specific startup at concurrency handling kung kailangan.

**26. Bakit SQLite locally at PostgreSQL sa hosting?**  
Madaling magsimula sa SQLite dahil file-based ito. Sa hosting, hiwalay ang persistent PostgreSQL database sa Render service at puwedeng gamitin sa magkakasabay na requests. Magkaiba ang application deployment at paglipat ng existing local records.

**27. Paano dine-deploy at paano alam na healthy?**  
Ang `render.yaml` ang nagko-configure ng Python build, Gunicorn start, at `/health`. Ang health endpoint ay nagche-check na nakaka-query ang app sa database. Para sa smoke test, i-check din ang actual sign-in at report access sa verified URL. [Deployment guide](deployment.md)

**28. Automatic bang malilipat ang local SQLite data sa Neon?**  
Hiwalay ang data migration. Sa bagong hosted database, gumagawa ang startup ng schema at fictional demo records kapag empty. Ang existing SQLite rows ay nangangailangan ng sariling migration at verification bago gamitin ang hosted copy bilang official data.

**29. Deployed na ba talaga?**  
Kung may verified URL, sabihin ang URL at ipakita ang `/health` at sign-in. Kung wala pang na-verify na link, ang honest answer ay handa ang deployment configuration at verified ang local workflows. Ang commit title o screenshot ay kulang para patunayang online ang service.

**30. Ano ang limitations at next improvements?**  
Batch-level ang monitoring. Walang individual tree IDs, offline field sync, o automatic tree detection sa current scope. Para sa production rollout, kasama sa deployment guide ang individual credentials, sign-in rate limiting, at tested backup and restore. Pumili ng next improvement na kayang i-justify ayon sa actual need.

**31. Gumamit ba kayo ng AI? Ano ang ginawa mismo ng grupo?**  
Sabihin ang totoong AI assistance na ginamit at ipakita ang code o artifacts na personal ninyong ni-review, tinest, o binago. Nasa README ang existing disclosure at baseline explanation. Ang bawat member dapat kayang ipaliwanag ang input, rule, output, at test ng part niya. [README at disclosure](../README.md#16-ai-usage-disclosure)

**32. Para saan ang optional direct PostgreSQL URL?**  
Ang `DATABASE_URL` ang ginagamit para sa normal app requests. Kung may `DATABASE_URL_UNPOOLED` na tugma ang Neon branch, database at role, iyon ang puwedeng gamitin sa startup schema setup. Nasa Render environment ang values. Variable names lang ang ipakita sa presentation.

**33. Kumusta ang reliability ng audit trail kung mag-fail ang save?**  
Sabay kino-commit ang corrected visit at ang audit history. Kapag nag-fail ang history write, nire-roll back din ang visit correction. May regression test para rito.

**34. Paano binubuo ang survival trend?**  
Inaayos ang eligible visits sa chronological order. Sa bawat date, pinapalitan ang previous alive count ng batch ng mas bagong observation. Isang beses lang nadadagdag sa denominator ang original planted count ng bawat batch. Hanggang 12 latest inspection dates ang chart.

**35. Ano ang CRUD at saan ito makikita?**  
Create, Read, Update, Delete ang operations sa records. Halimbawa, Admin puwedeng mag-create at mag-update ng site, parehong roles puwedeng mag-read ayon sa scope, at Admin lang ang puwedeng mag-delete kapag walang dependent batch. Sa API, karaniwang gamit ang `POST`, `GET`, `PUT`, at `DELETE` para sa mga operation na iyon.

## 8. Evidence at mabilisang rehearsal

**Latest local run · 9 December 2026** — **56 automated tests passed** sa branch snapshot na `774ffb7`. Ni-rerun din ang comparison at pareho ang result na **4/6 baseline** at **6/6 engineered**. Para sa hosted status, gamitin ang actual URL at smoke-test result ng grupo.

| Gustong i-verify | Saan makikita |
| --- | --- |
| Baseline comparison | `python -m scripts.compare` o `/compare` |
| Full local unit at integration suite | `python -m unittest discover -s tests -v` gamit ang project virtual environment |
| Desktop at phone browser evidence | [Browser verification notes](browser-results.md) at [workflow screenshots](../static/evidence/usability/) |
| Running app at database check | `/health`, saka smoke test sa sign-in, scoped view, at report export |
| Hosting configuration | [Render Blueprint](../render.yaml) at [deployment guide](deployment.md) |

**Last-minute drill**

1. Sa loob ng 30 seconds, ipaliwanag ang problem, users at outcome.
2. Nang walang notes, i-compute ang unaccounted, weighted survival at coverage sa example sa itaas.
3. I-trace ang isang visit mula sa form o CSV hanggang sa validation, database, at report.
4. Sabihin kung ano ang exact behavior sa duplicate, out-of-scope URL, invalid counts, at GBIF outage.
5. Sagutin ang deployment status at AI disclosure gamit ang kasalukuyang evidence ng grupo.

**Kapag may tanong sa defense**, simulan sa direktang sagot, magbigay ng isang example o rule, tapos ituro ang page, file, o test na nagpapatunay. Kung may part na hindi pa verified, sabihin kung alin at paano iyon ite-test.
