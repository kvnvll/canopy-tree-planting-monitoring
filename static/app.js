"use strict";

const csrf = document.querySelector('meta[name="csrf-token"]').content;
const byId = id => document.getElementById(id);
const make = (tag, content) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    return node;
};
const link = (href, label) => Object.assign(make("a", label), {href});

async function api(path, method = "GET", payload) {
    const options = {method, headers: {"X-CSRF-Token": csrf}};
    if (payload instanceof FormData) {
        options.body = payload;
    } else if (payload !== undefined) {
        options.headers["Content-Type"] = "application/json";
        options.body = JSON.stringify(payload);
    }
    const response = await fetch(path, options);
    if (response.status === 204) return null;
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        const error = new Error(data.error || "The request could not be completed. Try again.");
        error.status = response.status;
        throw error;
    }
    return data;
}

function rowOf(values) {
    const row = make("tr");
    for (const value of values) {
        const cell = make("td");
        cell.append(value instanceof Node ? value : String(value ?? "—"));
        row.append(cell);
    }
    return row;
}

function emptyRow(columns, message) {
    const row = rowOf([message]);
    row.firstChild.colSpan = columns;
    return row;
}

function previewFile(input, image, show) {
    let current;
    const update = () => {
        if (current) URL.revokeObjectURL(current);
        current = input.files[0] ? URL.createObjectURL(input.files[0]) : null;
        if (current) image.src = current;
        show(Boolean(current));
    };
    input.addEventListener("change", update);
    return update;
}

function photoWidget(root) {
    const form = root.querySelector(".photo-form");
    if (!form) return;
    const image = root.querySelector("img");
    const figure = root.querySelector("figure");
    const caption = root.querySelector("figcaption");
    const status = root.querySelector(".photo-status");
    const remove = form.querySelector(".remove-photo");
    const save = form.querySelector("button:not([type])");
    const url = root.dataset.url;
    let savedSrc = image.getAttribute("src") || root.dataset.fallback || "";
    let savedCaption = caption.textContent;
    function showSaved() {
        figure.hidden = !savedSrc;
        if (savedSrc) image.src = savedSrc;
        else image.removeAttribute("src");
        caption.textContent = savedCaption;
    }
    const refreshPreview = previewFile(form.elements.photo, image, selected => {
        if (selected) {
            figure.hidden = false;
            caption.textContent = "Preview · Save photo to attach it.";
        } else showSaved();
    });
    async function change(method) {
        if (save.disabled) return;
        const payload = method === "POST" ? new FormData(form) : undefined;
        [save.disabled, remove.disabled] = [true, true];
        status.classList.remove("error");
        status.textContent = method === "POST" ? "Saving photo…" : "Removing photo…";
        try {
            const result = await api(url, method, payload);
            const saved = method === "POST";
            savedSrc = saved ? url + "?v=" + Date.now() : root.dataset.fallback || "";
            savedCaption = saved ? result.caption || "Uploaded field photo" : "Illustrative photo · Example only";
            form.elements.photo.value = "";
            form.elements.caption.value = saved ? result.caption : "";
            remove.hidden = !saved;
            refreshPreview();
            status.textContent = saved ? "Photo saved." : "Photo removed.";
        } catch (error) {
            status.classList.add("error");
            status.textContent = error.message;
        } finally {
            [save.disabled, remove.disabled] = [false, false];
        }
    }
    form.onsubmit = event => {
        event.preventDefault();
        change("POST");
    };
    remove.onclick = () => {
        if (window.confirm("Remove this field photo?")) change("DELETE");
    };
}

function rowValues(resource, record) {
    const none = "Not yet monitored";
    const role = record.role === "admin" ? "Admin" : "Field Monitor";
    const values = {
        sites: () => [link("/sites/" + record.id, record.name), record.municipality, record.barangay,
                      record.monitor_name || "Unassigned", record.related_count, record.last_inspected || none],
        batches: () => [link("/batches/" + record.id, record.species), record.site_name, record.planted_on,
                        record.planted, record.related_count, record.last_inspected || none],
        visits: () => [link("/visits/" + record.id, record.batch_name || "#" + record.batch_id),
                       record.visited_on, record.alive, record.dead, record.unaccounted, record.notes || "—"],
        users: () => [record.username, role, record.assignments?.join(", ") || "No sites assigned"]
    };
    return values[resource]();
}

async function recordsPage(root) {
    const resource = root.dataset.resource;
    const admin = root.dataset.admin === "yes";
    const columns = root.dataset.fields.split(",").length + 2;
    const endpoint = "/api/" + resource;
    const form = byId("record-form");
    const editor = byId("editor");
    const status = byId("record-status");
    const error = byId("editor-error");
    const heading = byId("editor-title");
    const addTitle = heading.textContent;
    const add = byId("add-record");
    const select = form.querySelector("select");
    const searchRecords = byId("record-search");
    const filter = byId("record-filter");
    const saveResult = byId("save-result");
    const params = new URLSearchParams(location.search);
    searchRecords.value = params.get("q") || "";
    const filterKey = {sites: "municipality", batches: "site_id", visits: "batch_name", users: "role"}[resource];
    const photoInput = byId("visit-photo");
    const preview = byId("visit-photo-preview");
    const updateFile = photoInput && previewFile(photoInput, preview, selected => { preview.hidden = !selected; });
    const batchOptions = new Map();
    let records = [];
    let previous = null;
    let selected = null;
    let selectionVersion = 0;
    let contextVersion = 0;
    let saving = false;
    if (add) add.disabled = true;

    function clearErrors() {
        error.textContent = "";
        for (const input of form.querySelectorAll("[aria-invalid]")) {
            input.removeAttribute("aria-invalid");
            const descriptions = (input.getAttribute("aria-describedby") || "").split(/\s+/)
                .filter(id => id && id !== "inline-field-error");
            if (descriptions.length) input.setAttribute("aria-describedby", descriptions.join(" "));
            else input.removeAttribute("aria-describedby");
        }
        form.querySelector(".field-error")?.remove();
    }

    function showError(message) {
        clearErrors();
        const fieldRules = [
            [/alive plus dead|alive count/i, "alive"], [/dead count/i, "dead"],
            [/visit date|already has a visit/i, "visited_on"], [/seedlings planted/i, "planted"],
            [/planting date/i, "planted_on"], [/password/i, "password"], [/username/i, "username"],
            [/inspection interval/i, "inspection_interval_days"], [/reason/i, "reason"]
        ];
        const target = fieldRules.find(([pattern]) => pattern.test(message));
        const input = target && form.elements[target[1]];
        if (!input) {
            error.textContent = message;
            return;
        }
        const note = make("small", message);
        note.id = "inline-field-error";
        note.className = "field-error error";
        note.setAttribute("role", "alert");
        input.setAttribute("aria-invalid", "true");
        const description = input.getAttribute("aria-describedby");
        input.setAttribute("aria-describedby", description ? description + " " + note.id : note.id);
        input.closest("label").append(note);
        input.focus();
    }

    function visitPreview() {
        const output = byId("visit-preview");
        if (!output) return;
        const batch = batchOptions.get(select.value);
        const alive = form.elements.alive.valueAsNumber;
        const dead = form.elements.dead.valueAsNumber;
        output.classList.remove("error");
        if (!batch || !Number.isInteger(alive) || !Number.isInteger(dead)) {
            output.textContent = "Enter both counts to preview the result.";
            return;
        }
        const remaining = batch.planted - alive - dead;
        if (alive < 0 || dead < 0 || remaining < 0) {
            output.classList.add("error");
            output.textContent = "Alive and dead counts must fit within the original planting count.";
            return;
        }
        output.textContent = remaining + " unaccounted · " + (alive * 100 / batch.planted).toFixed(2) + "% survival (preview)";
    }

    async function visitContext() {
        const target = byId("visit-context");
        if (!target) return;
        const version = ++contextVersion;
        const batch = batchOptions.get(select.value);
        previous = null;
        visitPreview();
        if (!batch) {
            target.textContent = "Choose a batch for planting and inspection details.";
            return;
        }
        const description = batch.site_name + " · " + batch.species + " #" + batch.id
            + " · " + batch.planted + " originally planted on " + batch.planted_on;
        target.textContent = description + " · Loading prior inspection…";
        try {
            const visits = await api("/api/visits?batch_id=" + batch.id);
            if (version !== contextVersion) return;
            previous = visits.filter(item => item.id !== selected)
                .sort((a, b) => b.visited_on.localeCompare(a.visited_on));
            renderVisitContext();
        } catch (problem) {
            if (version === contextVersion) target.textContent = description + " · " + problem.message;
        }
    }

    function renderVisitContext() {
        if (!previous) return;
        const target = byId("visit-context");
        const batch = batchOptions.get(select.value);
        const date = form.elements.visited_on.value;
        const prior = previous.find(visit => !date || visit.visited_on < date);
        target.textContent = batch.site_name + " · " + batch.species + " #" + batch.id
            + " · " + batch.planted + " originally planted on " + batch.planted_on + " · "
            + (prior ? "Previous: " + prior.visited_on + ", " + prior.alive + " alive, " + prior.dead + " dead."
                     : "No prior inspection" + (date ? " before this date." : " yet."));
    }

    function edit(record) {
        if (saving) return;
        selectionVersion++;
        selected = record?.id ?? null;
        form.reset();
        saveResult.hidden = true;
        updateFile?.();
        clearErrors();
        byId("gbif-results")?.replaceChildren();
        if (byId("gbif-status")) byId("gbif-status").textContent = "";
        for (const input of form.elements) {
            if (input.name && record?.[input.name] != null) input.value = record[input.name];
        }
        heading.textContent = selected ? "Edit record #" + selected : addTitle;
        if (resource === "users") form.elements.password.required = selected === null;
        const reason = byId("correction-reason");
        if (reason) {
            reason.hidden = selected === null;
            form.elements.reason.disabled = selected === null;
            form.elements.reason.required = selected !== null;
        }
        editor.hidden = false;
        form.querySelector("input, select").focus();
        visitContext();
    }

    function showSaved(record, uploadError) {
        const message = byId("save-result-message");
        const links = byId("save-result-links");
        const addLink = (href, label) => {
            const action = link(href, label);
            action.className = links.children.length ? "button secondary" : "button";
            links.append(action);
        };
        const route = (path, query) => path + "?" + new URLSearchParams(query);
        byId("save-result-title").textContent = {
            sites: "Planting site saved", batches: "Planting batch saved",
            visits: "Inspection saved", users: "Field Monitor saved"
        }[resource];
        message.textContent = "";
        links.replaceChildren();
        if (resource === "sites") {
            message.textContent = record.name + " is ready for planting batches.";
            addLink(route("/records/batches", {new: 1, site_id: record.id}), "Add planting batch");
            addLink("/sites/" + record.id, "Open site details");
            if (record.monitor_id == null) addLink(route("/records/sites", {edit: record.id}), "Assign a Field Monitor");
        } else if (resource === "batches") {
            message.textContent = record.species + " · " + record.planted + " seedlings planted.";
            addLink("/batches/" + record.id, "Open batch details");
            addLink(route("/records/visits", {new: 1, batch_id: record.id}), "Record inspection");
        } else if (resource === "visits") {
            const batch = batchOptions.get(String(record.batch_id));
            message.textContent = record.alive + " alive · " + record.dead + " dead · " + record.unaccounted
                + " unaccounted · " + record.survival_rate.toFixed(2) + "% survival.";
            if (uploadError) message.append(" Photo was not saved: " + uploadError + " Retry in inspection details.");
            addLink("/batches/" + record.batch_id + "#visit-" + record.id, "Open batch history");
            if (batch) addLink(route("/reports", {
                as_of: record.visited_on, site_id: batch.site_id, species: batch.species
            }), "View survival report");
            addLink("/visits/" + record.id, "Open inspection details");
        } else {
            message.textContent = "Assign " + record.username + " to an existing site, or create a site and assign them there.";
            addLink("/records/sites", "Choose an existing site");
            addLink(route("/records/sites", {new: 1, monitor_id: record.id}), "Create a site for this monitor");
        }
        saveResult.hidden = false;
        saveResult.focus();
    }

    function renderRecords() {
        const query = searchRecords.value.trim().toLowerCase();
        const visible = records.filter(record => (!filter.value || String(record[filterKey]) === filter.value)
            && Object.values(record).some(value => String(value ?? "").toLowerCase().includes(query)));
        byId("record-rows").replaceChildren(...visible.map(record => {
            const actions = make("div");
            actions.className = "actions";
            if (admin && (resource !== "users" || record.role === "monitor")) {
                const change = make("button", "Edit");
                change.className = "secondary compact";
                change.onclick = () => edit(record);
                const remove = make("button", "Delete");
                remove.className = "secondary compact";
                remove.onclick = async () => {
                    if (!window.confirm("Delete record #" + record.id + "? This cannot be undone.")) return;
                    remove.disabled = true;
                    try {
                        await api(endpoint + "/" + record.id, "DELETE");
                        await reload();
                        status.textContent = "Record deleted.";
                    } catch (problem) {
                        status.textContent = problem.message;
                        remove.disabled = false;
                    }
                };
                actions.append(change, remove);
            }
            if (!actions.children.length) actions.textContent = "—";
            return rowOf([record.id, ...rowValues(resource, record), actions]);
        }));
        if (!visible.length) byId("record-rows").append(emptyRow(columns, "No records match your search or filters."));
        status.textContent = visible.length + " of " + records.length + " records";
    }

    async function reload() {
        records = await api(endpoint);
        const chosen = filter.value;
        const options = new Map();
        for (const row of records) {
            if (!row[filterKey]) continue;
            const value = String(row[filterKey]);
            const label = resource === "batches" ? row.site_name : resource === "users"
                ? (value === "admin" ? "Admin" : "Field Monitor") : value;
            options.set(value, label);
        }
        const duplicates = new Set();
        const labels = new Set();
        for (const label of options.values()) {
            if (labels.has(label)) duplicates.add(label);
            labels.add(label);
        }
        const sorted = [...options].sort((a, b) => a[1].localeCompare(b[1]));
        filter.replaceChildren(new Option("All", ""), ...sorted.map(([value, label]) =>
            new Option(duplicates.has(label) ? label + " (#" + value + ")" : label, value)));
        if (options.has(chosen)) filter.value = chosen;
        renderRecords();
    }

    searchRecords.addEventListener("input", renderRecords);
    filter.addEventListener("change", renderRecords);
    form.addEventListener("input", event => {
        const invalid = form.querySelector("[aria-invalid]");
        const changedCount = ["alive", "dead"].includes(event.target.name);
        if (invalid === event.target || (changedCount && ["alive", "dead"].includes(invalid?.name))) clearErrors();
    });
    if (resource === "visits") {
        select.addEventListener("change", visitContext);
        form.elements.visited_on.addEventListener("input", renderVisitContext);
        form.elements.alive.addEventListener("input", visitPreview);
        form.elements.dead.addEventListener("input", visitPreview);
    }
    if (add) add.onclick = () => edit();
    byId("cancel-record").onclick = () => {
        selectionVersion++;
        contextVersion++;
        editor.hidden = true;
        add?.focus();
    };
    form.onsubmit = async event => {
        event.preventDefault();
        if (saving) return;
        const button = form.querySelector("button:not([type])");
        const file = photoInput?.files[0];
        saving = true;
        button.disabled = true;
        byId("cancel-record").disabled = true;
        clearErrors();
        try {
            const result = await api(endpoint + (selected ? "/" + selected : ""), selected ? "PUT" : "POST",
                                     Object.fromEntries(new FormData(form)));
            let uploadError = "";
            if (file) {
                const data = new FormData();
                data.append("photo", file);
                try {
                    await api(endpoint + "/" + result.id + "/photo", "POST", data);
                } catch (problem) {
                    uploadError = problem.message;
                }
            }
            editor.hidden = true;
            showSaved(result, uploadError);
            await reload();
            status.textContent = "Record saved.";
        } catch (problem) {
            if (editor.hidden) status.textContent = problem.message;
            else showError(problem.message);
        } finally {
            saving = false;
            button.disabled = false;
            byId("cancel-record").disabled = false;
        }
    };

    const search = byId("gbif-search");
    if (search) form.elements.scientific_name.addEventListener("input", () => {
        selectionVersion++;
        form.elements.gbif_id.value = "";
        byId("gbif-results").replaceChildren();
        byId("gbif-status").textContent = "";
    });
    if (search) search.onclick = async () => {
        const version = selectionVersion;
        const result = byId("gbif-results");
        const message = byId("gbif-status");
        const scientificName = form.elements.scientific_name;
        const query = scientificName.value.trim().replace(/\s+/g, " ");
        result.replaceChildren();
        if ([...query].length < 2 || [...query].length > 100) {
            message.textContent = "Enter 2 to 100 characters for a scientific name.";
            scientificName.focus();
            return;
        }
        search.disabled = true;
        message.textContent = "Searching GBIF…";
        try {
            const {results} = await api("/api/species?" + new URLSearchParams({q: query}));
            if (version !== selectionVersion) return;
            message.textContent = results.length ? "Select a candidate." : "No matches. Try another name or enter it manually.";
            for (const candidate of results) {
                const choice = make("button", candidate.scientific_name + " · " + candidate.status + " · " + candidate.gbif_id);
                choice.type = "button";
                choice.className = "secondary";
                choice.onclick = () => {
                    form.elements.scientific_name.value = candidate.scientific_name;
                    form.elements.gbif_id.value = candidate.gbif_id;
                    result.replaceChildren();
                    message.textContent = "Species selected.";
                };
                result.append(choice);
            }
        } catch (problem) {
            if (version === selectionVersion) {
                message.textContent = problem.status ? problem.message : "GBIF could not be reached. You can enter the species manually.";
                if (problem.status >= 400 && problem.status < 500 && problem.status !== 429) return;
                const retry = make("button", "Retry GBIF lookup");
                retry.type = "button";
                retry.className = "secondary";
                retry.onclick = () => search.click();
                result.append(retry);
            }
        } finally {
            search.disabled = false;
        }
    };

    try {
        if (add && select) {
            const [path, allowed, label] = {
                sites: ["/api/users", user => user.role === "monitor", user => user.username],
                batches: ["/api/sites", () => true, site => site.name],
                visits: ["/api/batches", () => true, batch => "#" + batch.id + " · " + batch.species + " · " + batch.site_name]
            }[resource];
            for (const record of (await api(path)).filter(allowed)) {
                select.add(new Option(label(record), record.id));
                if (resource === "visits") batchOptions.set(String(record.id), record);
            }
            add.disabled = select.required && !select.options.length;
            if (add.disabled) {
                add.title = "Create or assign an eligible record first.";
            } else if (select.required && select.options.length > 1) {
                select.add(new Option(resource === "visits" ? "Choose a batch" : "Choose a site", ""), 0);
                select.value = "";
            }
        } else if (add) {
            add.disabled = false;
        }
        await reload();
        const editRecord = admin && records.find(record => String(record.id) === params.get("edit"));
        if (editRecord) edit(editRecord);
        else if (add && !add.disabled && params.get("new") === "1") {
            edit({batch_id: params.get("batch_id"), site_id: params.get("site_id"), monitor_id: params.get("monitor_id")});
        } else if (add?.disabled && select?.required && !select.options.length) {
            status.textContent = resource === "visits"
                ? "No batches available. " + (admin ? "Add a planting batch first." : "Ask your Admin to assign a site with a batch.")
                : "Add a planting site before creating a batch.";
            if (admin) status.append(" ", link(resource === "visits" ? "/records/batches?new=1" : "/records/sites?new=1",
                                               resource === "visits" ? "Add planting batch" : "Add planting site"));
        }
    } catch (problem) {
        status.textContent = problem.message;
    }
}

const menu = byId("menu-toggle");
if (menu) {
    const navigation = byId(menu.getAttribute("aria-controls"));
    const toggle = open => {
        menu.setAttribute("aria-expanded", String(open));
        document.body.classList.toggle("menu-open", open);
        if (!open) menu.focus();
    };
    menu.onclick = () => toggle(menu.getAttribute("aria-expanded") === "false");
    document.addEventListener("keydown", event => {
        if (menu.getAttribute("aria-expanded") !== "true") return;
        if (event.key === "Escape") toggle(false);
        if (event.key === "Tab" && !event.shiftKey && event.target === menu) {
            event.preventDefault();
            navigation.querySelector("a").focus();
        }
    });
}
if (byId("records")) recordsPage(byId("records"));
if (byId("print")) byId("print").onclick = () => window.print();
for (const [formId, pending] of [["report-filters", "Loading report…"], ["import-form", "Importing visits…"]]) {
    const form = byId(formId);
    if (!form) continue;
    const submit = form.querySelector("button");
    const label = submit.textContent;
    form.addEventListener("submit", () => {
        submit.disabled = true;
        submit.textContent = pending;
    });
    window.addEventListener("pageshow", () => {
        submit.disabled = false;
        submit.textContent = label;
    });
}
document.querySelectorAll("[data-photo-widget]").forEach(photoWidget);
function openVisitLink() {
    if (/^#visit-\d+$/.test(location.hash)) {
        const detail = byId(location.hash.slice(1));
        if (detail) detail.open = true;
    }
}
openVisitLink();
window.addEventListener("hashchange", openVisitLink);

