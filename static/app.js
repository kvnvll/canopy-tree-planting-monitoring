"use strict";

const csrf = document.querySelector('meta[name="csrf-token"]').content;
const byId = id => document.getElementById(id);
const make = (tag, content) => {
    const node = document.createElement(tag);
    if (content !== undefined) node.textContent = content;
    return node;
};
const link = (href, label) => Object.assign(make("a", label), {href});
let notificationTimer;
function showNotification(message, kind = "success") {
    const notification = byId("app-notification");
    const content = byId("app-notification-message");
    if (!notification || !content) return;
    content.textContent = message;
    notification.dataset.kind = kind;
    notification.hidden = false;
    window.clearTimeout(notificationTimer);
    notificationTimer = window.setTimeout(() => { notification.hidden = true; }, 7000);
}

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

let googleMapsPromise;
function loadGoogleMaps(apiKey) {
    if (window.google?.maps?.importLibrary) return Promise.resolve(window.google.maps);
    if (!apiKey) return Promise.reject(new Error("Google Maps is not configured. Add GOOGLE_MAPS_API_KEY to your environment."));
    if (!googleMapsPromise) {
        googleMapsPromise = new Promise((resolve, reject) => {
            const callbackName = "__canopyGoogleMapsReady";
            window[callbackName] = () => {
                delete window[callbackName];
                resolve(window.google.maps);
            };
            const script = document.createElement("script");
            script.nonce = document.querySelector("script[nonce]")?.nonce || "";
            script.src = `https://maps.googleapis.com/maps/api/js?key=${encodeURIComponent(apiKey)}&callback=${callbackName}&v=weekly`;
            script.async = true;
            script.onerror = () => {
                delete window[callbackName];
                googleMapsPromise = null;
                reject(new Error("Google Maps could not load. Check the API key, key restrictions, and network connection."));
            };
            document.head.append(script);
        });
    }
    return googleMapsPromise;
}

let markerClustererPromise;
function loadMarkerClusterer() {
    if (window.markerClusterer?.MarkerClusterer) return Promise.resolve(window.markerClusterer.MarkerClusterer);
    if (!markerClustererPromise) {
        markerClustererPromise = new Promise((resolve, reject) => {
            const script = document.createElement("script");
            script.nonce = document.querySelector("script[nonce]")?.nonce || "";
            script.src = "https://unpkg.com/@googlemaps/markerclusterer@2.5.3/dist/index.min.js";
            script.async = true;
            script.onload = () => window.markerClusterer?.MarkerClusterer
                ? resolve(window.markerClusterer.MarkerClusterer)
                : reject(new Error("The Google Maps marker clustering library could not be initialized."));
            script.onerror = () => reject(new Error("The Google Maps marker clustering library could not be loaded."));
            document.head.append(script);
        });
    }
    return markerClustererPromise;
}

let leafletPromise;
function loadLeaflet() {
    if (window.L) return Promise.resolve(window.L);
    if (!leafletPromise) {
        leafletPromise = new Promise((resolve, reject) => {
            const css = document.createElement("link");
            css.rel = "stylesheet";
            css.href = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.css";
            document.head.append(css);
            const script = document.createElement("script");
            script.nonce = document.querySelector("script[nonce]")?.nonce || "";
            script.src = "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js";
            script.onload = () => resolve(window.L);
            script.onerror = () => reject(new Error("The map library could not be loaded. Check your connection and try again."));
            document.head.append(script);
        });
    }
    return leafletPromise;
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
            showNotification(saved ? "Photo saved successfully." : "Photo removed successfully.");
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
    const select = resource === "sites" ? form.elements.monitor_id : form.querySelector("select");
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

    let pangasinanMunicipalities = [];
    const municipalityField = resource === "sites" ? form.elements.municipality : null;
    const barangayField = resource === "sites" ? form.elements.barangay : null;
    function normalizeMunicipality(name) {
        return String(name || "").toLocaleLowerCase().replace(/^city of\s+/, "")
            .replace(/\s+city$/, "").trim();
    }
    function renderBarangayOptions(municipality, selectedBarangay = "") {
        const selected = pangasinanMunicipalities.find(item =>
            normalizeMunicipality(item.name) === normalizeMunicipality(municipality));
        barangayField.replaceChildren(new Option("Select a barangay", ""));
        if (selected) {
            for (const barangay of selected.barangays) barangayField.add(new Option(barangay, barangay));
        }
        if (selectedBarangay && !Array.from(barangayField.options).some(option => option.value === selectedBarangay)) {
            barangayField.add(new Option(`${selectedBarangay} (existing entry)`, selectedBarangay));
        }
        barangayField.disabled = !municipality;
        if (selectedBarangay) barangayField.value = selectedBarangay;
    }
    async function loadSiteLocationOptions() {
        const response = await fetch("/static/pangasinan_locations.json");
        if (!response.ok) throw new Error("Pangasinan municipality and barangay choices could not be loaded. Refresh and try again.");
        const data = await response.json();
        if (!Array.isArray(data.municipalities) || data.municipalities.length !== 48
                || data.municipalities.some(item => !item.name || !Array.isArray(item.barangays))) {
            throw new Error("Pangasinan location data is incomplete. Site editing is unavailable until it can be loaded.");
        }
        pangasinanMunicipalities = data.municipalities;
        pangasinanMunicipalities.sort((left, right) =>
            left.name.localeCompare(right.name, undefined, {sensitivity: "base"}));
        municipalityField.replaceChildren(new Option("Select a municipality or city", ""),
            ...pangasinanMunicipalities.map(item => new Option(item.name, item.name)));
        barangayField.replaceChildren(new Option("Select a municipality first", ""));
        barangayField.disabled = true;
        municipalityField.addEventListener("change", () => {
            renderBarangayOptions(municipalityField.value);
            if (municipalityField.value) scheduleBarangayLookup();
        });
        barangayField.addEventListener("change", scheduleBarangayLookup);
    }
    function setSiteLocationValues(record) {
        const municipality = record?.municipality ?? "";
        const selected = pangasinanMunicipalities.find(item =>
            normalizeMunicipality(item.name) === normalizeMunicipality(municipality));
        if (municipality && !selected && !Array.from(municipalityField.options).some(option => option.value === municipality)) {
            municipalityField.add(new Option(`${municipality} (existing entry)`, municipality));
        }
        municipalityField.value = selected?.name || municipality;
        renderBarangayOptions(municipalityField.value, record?.barangay ?? "");
    }

    let pickerMap, pickerMarker, pickerAdvancedMarker, pickerGoogle, pickerPlaces;
    let pickerBarangayTimer, pickerLookupVersion = 0, lastNominatimRequest = 0;
    let nominatimQueue = Promise.resolve();
    function cancelBarangayLookup() {
        window.clearTimeout(pickerBarangayTimer);
        pickerLookupVersion++;
    }
    function searchNominatim(query) {
        const request = nominatimQueue.then(async () => {
            const delay = Math.max(0, 1100 - (Date.now() - lastNominatimRequest));
            if (delay) await new Promise(resolve => window.setTimeout(resolve, delay));
            lastNominatimRequest = Date.now();
            const params = new URLSearchParams({format:"jsonv2", limit:"5", countrycodes:"ph", bounded:"1",
                viewbox:"116.5,21.5,127.5,4.2", q:query});
            const response = await fetch(`https://nominatim.openstreetmap.org/search?${params}`,
                {headers:{Accept:"application/json"}});
            if (!response.ok) throw new Error("Location search is temporarily unavailable.");
            return response.json();
        });
        nominatimQueue = request.catch(() => {});
        return request;
    }
    function pangasinanPlace(results) {
        return results.find(item => Number(item.lat) >= 15.6 && Number(item.lat) <= 16.6
            && Number(item.lon) >= 119.5 && Number(item.lon) <= 121.2);
    }
    function clearLocationSuggestion() {
        byId("site-search-coordinate-preview").hidden = true;
    }
    function showLocationSuggestion(lat, lon) {
        if (pickerGoogle) {
            pickerMap.setCenter({lat, lng:lon});
            pickerMap.setZoom(15);
        } else {
            pickerMap.setView([lat, lon], 15);
        }
        byId("site-search-latitude").textContent = lat.toFixed(6);
        byId("site-search-longitude").textContent = lon.toFixed(6);
        byId("site-search-coordinate-preview").hidden = false;
        const status = byId("site-picker-status");
        status.textContent = "Approximate barangay area found. Click the exact planting location to set coordinates; this search did not change the coordinate fields.";
        status.classList.remove("error");
    }
    function scheduleBarangayLookup() {
        window.clearTimeout(pickerBarangayTimer);
        const version = ++pickerLookupVersion;
        clearLocationSuggestion();
        const barangay = form.elements.barangay.value.trim();
        const municipality = form.elements.municipality.value.trim();
        if (!barangay || !municipality) return;
        const query = `${barangay}, ${municipality}, Pangasinan, Philippines`;
        pickerBarangayTimer = window.setTimeout(async () => {
            const status = byId("site-picker-status");
            status.textContent = "Finding the approximate barangay area...";
            status.classList.remove("error");
            try {
                const results = await searchNominatim(query);
                if (version !== pickerLookupVersion) return;
                const place = pangasinanPlace(results);
                if (!place) throw new Error("No matching Pangasinan barangay was found. Check the spelling or choose the location on the map.");
                showLocationSuggestion(Number(place.lat), Number(place.lon));
            } catch (problem) {
                if (version !== pickerLookupVersion) return;
                status.textContent = problem.message;
                status.classList.add("error");
            }
        }, 350);
    }
    function bindCoordinatePickerFields() {
        for (const field of [form.elements.latitude, form.elements.longitude])
            field.addEventListener("input", () => {
                clearLocationSuggestion();
                setPointFromFields(false);
            });
    }
    async function showCoordinatePicker(record) {
        const host = byId("site-picker-map");
        if (resource !== "sites" || !host) return;
        const pickerStatus = byId("site-picker-status");
        try {
            if (host.dataset.googleMapsKey) {
                pickerGoogle = await loadGoogleMaps(host.dataset.googleMapsKey);
                const [{Map}, markerLib, placesLib] = await Promise.all([
                    pickerGoogle.importLibrary("maps"), pickerGoogle.importLibrary("marker"), pickerGoogle.importLibrary("places")
                ]);
                pickerAdvancedMarkerClass = markerLib.AdvancedMarkerElement;
                pickerPlaces = placesLib.Place;
                if (!pickerMap) {
                    const bounds = new pickerGoogle.LatLngBounds({lat: 4.2, lng: 116.5}, {lat: 21.5, lng: 127.5});
                    pickerMap = new Map(host, {center: {lat: 12.8797, lng: 121.774}, zoom: 5,
                        mapId: "DEMO_MAP_ID", mapTypeId: pickerGoogle.MapTypeId.SATELLITE,
                        restriction: {latLngBounds: bounds, strictBounds: true}, minZoom: 4,
                        zoomControl: true, mapTypeControl: true, fullscreenControl: false, streetViewControl: false});
                    pickerMap.addListener("click", event => setPoint(event.latLng.lat(), event.latLng.lng(), true));
                    bindCoordinatePickerFields();
                    const locationSearch = byId("site-location-search");
                    const searchLocation = async () => {
                        const query = locationSearch.value.trim();
                        clearLocationSuggestion();
                        if (query.length < 2) { pickerStatus.textContent = "Enter a place name to search."; return; }
                        const button = byId("site-location-search-button");
                        button.disabled = true;
                        try {
                            const {places} = await pickerPlaces.searchByText({textQuery: `${query} Philippines`,
                                fields: ["displayName", "formattedAddress", "location"], maxResultCount: 8, region: "ph",
                                locationRestriction: new pickerGoogle.LatLngBounds({lat: 4.2, lng: 116.5}, {lat: 21.5, lng: 127.5})});
                            const place = (places || []).find(item => item.location
                                && item.location.lat() >= 4.2 && item.location.lat() <= 21.5
                                && item.location.lng() >= 116.5 && item.location.lng() <= 127.5
                                && item.location.lat() >= 15.6 && item.location.lat() <= 16.6
                                && item.location.lng() >= 119.5 && item.location.lng() <= 121.2);
                            if (!place) throw new Error("No Pangasinan place was found. Try a nearby barangay or landmark.");
                            showLocationSuggestion(place.location.lat(), place.location.lng());
                        } catch (error) { pickerStatus.textContent = error.message; pickerStatus.classList.add("error"); }
                        finally { button.disabled = false; }
                    };
                    byId("site-location-search-button").onclick = searchLocation;
                    locationSearch.addEventListener("keydown", event => {
                        if (event.key === "Enter") { event.preventDefault(); searchLocation(); }
                    });
                    byId("site-use-location").onclick = () => {
                        if (!navigator.geolocation) { pickerStatus.textContent = "GPS is not available in this browser."; return; }
                        navigator.geolocation.getCurrentPosition(({coords}) => {
                            const {latitude: lat, longitude: lon} = coords;
                            if (lat < 4.2 || lat > 21.5 || lon < 116.5 || lon > 127.5) {
                                pickerStatus.textContent = "Your current location is outside the Philippines.";
                                return;
                            }
                            setPoint(lat, lon, true);
                            pickerMap.setZoom(16);
                        }, error => { pickerStatus.textContent = `Could not get GPS location: ${error.message}`; },
                        {enableHighAccuracy: true, timeout: 10000, maximumAge: 30000});
                    };
                }
                const lat = record?.latitude, lon = record?.longitude;
                if (Number.isFinite(lat) && Number.isFinite(lon)) { pickerMap.setCenter({lat, lng: lon}); pickerMap.setZoom(14); setPoint(lat, lon, false); }
                else { pickerMap.fitBounds(new pickerGoogle.LatLngBounds({lat: 4.2, lng: 116.5}, {lat: 21.5, lng: 127.5})); pickerMarker?.setMap?.(null); pickerAdvancedMarker && (pickerAdvancedMarker.map = null); }
                window.setTimeout(() => pickerGoogle.event.trigger(pickerMap, "resize"), 80);
                if (!Number.isFinite(lat) || !Number.isFinite(lon)) scheduleBarangayLookup();
            } else {
                const L = await loadLeaflet();
                if (!pickerMap) {
                    pickerMap = L.map(host, {scrollWheelZoom: false, maxBounds: philippinesBounds,
                        maxBoundsViscosity: 1.0, minZoom: 5}).fitBounds(philippinesBounds, {padding: [12, 12], maxZoom: 6});
                    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {maxZoom: 19,
                        attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'}).addTo(pickerMap);
                    pickerMap.on("click", event => setPoint(event.latlng.lat, event.latlng.lng, true));
                    bindCoordinatePickerFields();
                    byId("site-location-search-button").onclick = async () => {
                        const query = byId("site-location-search").value.trim();
                        clearLocationSuggestion();
                        if (!query) { pickerStatus.textContent = "Enter a place or address to search."; return; }
                        pickerStatus.textContent = "Searching...";
                        try {
                            const place = pangasinanPlace(await searchNominatim(query));
                            if (!place) throw new Error("No Pangasinan location was found. Try a nearby barangay or choose the exact point on the map.");
                            showLocationSuggestion(Number(place.lat), Number(place.lon));
                        } catch (problem) { pickerStatus.textContent = problem.message; }
                    };
                    byId("site-use-location").onclick = () => {
                        if (!navigator.geolocation) return;
                        navigator.geolocation.getCurrentPosition(({coords}) => {
                            if (coords.latitude < 4.2 || coords.latitude > 21.5 || coords.longitude < 116.5 || coords.longitude > 127.5) {
                                pickerStatus.textContent = "Your current location is outside the Philippines.";
                                return;
                            }
                            setPoint(coords.latitude, coords.longitude, true);
                        }, error => { pickerStatus.textContent = error.message; });
                    };
                }
                const lat = record?.latitude, lon = record?.longitude;
                if (Number.isFinite(lat) && Number.isFinite(lon)) { pickerMap.setView([lat, lon], 14); setPoint(lat, lon, false); }
                else { pickerMap.fitBounds(philippinesBounds, {padding: [12, 12], maxZoom: 6}); pickerMarker?.remove(); pickerMarker = null; }
                window.setTimeout(() => pickerMap.invalidateSize(), 80);
                pickerStatus.textContent = Number.isFinite(lat) && Number.isFinite(lon)
                    ? `Saved site coordinates: ${lat}, ${lon}. Click another point or drag the marker to update.`
                    : "Enter a barangay and municipality to center approximately, then click the exact planting point to set its coordinates.";
                if (!Number.isFinite(lat) || !Number.isFinite(lon)) scheduleBarangayLookup();
            }
        } catch (problem) {
            pickerStatus.textContent = problem.message;
            pickerStatus.classList.add("error");
        }
    }
    function setPoint(lat, lon, writeFields) {
        cancelBarangayLookup();
        if (writeFields) clearLocationSuggestion();
        const status = byId("site-picker-status");
        if (writeFields) {
            form.elements.latitude.value = lat.toFixed(6);
            form.elements.longitude.value = lon.toFixed(6);
        }
        if (pickerGoogle) {
            if (!pickerAdvancedMarker) {
                pickerAdvancedMarker = new pickerAdvancedMarkerClass({map: pickerMap, position: {lat, lng: lon},
                    gmpDraggable: true, title: "Selected planting site location"});
                pickerAdvancedMarker.addEventListener("gmp-dragend", () => {
                    const position = pickerAdvancedMarker.position;
                    setPoint(typeof position.lat === "function" ? position.lat() : position.lat,
                        typeof position.lng === "function" ? position.lng() : position.lng, true);
                });
            } else { pickerAdvancedMarker.map = pickerMap; pickerAdvancedMarker.position = {lat, lng: lon}; }
            status.textContent = `Preview: ${lat.toFixed(6)}, ${lon.toFixed(6)}. Drag the marker to adjust, then save.`;
        } else if (pickerMap && window.L) {
            if (!pickerMarker) pickerMarker = window.L.marker([lat, lon], {draggable: true}).addTo(pickerMap);
            else pickerMarker.setLatLng([lat, lon]);
            if (!pickerMarker._canopyDragBound) {
                pickerMarker.on("dragend", event => setPoint(event.target.getLatLng().lat, event.target.getLatLng().lng, true));
                pickerMarker._canopyDragBound = true;
            }
            status.textContent = `Preview: ${lat.toFixed(6)}, ${lon.toFixed(6)}. Save the site to keep this location.`;
        }
        status.classList.remove("error");
    }
    let pickerAdvancedMarkerClass;
    function setPointFromFields(center) {
        const latValue = form.elements.latitude.value.trim(), lonValue = form.elements.longitude.value.trim();
        const lat = Number(latValue), lon = Number(lonValue);
        if (!latValue || !lonValue || !Number.isFinite(lat) || !Number.isFinite(lon)
                || lat < 4.2 || lat > 21.5 || lon < 116.5 || lon > 127.5) {
            if (pickerGoogle) pickerAdvancedMarker && (pickerAdvancedMarker.map = null);
            else { pickerMarker?.remove(); pickerMarker = null; }
            byId("site-picker-status").textContent = "Enter valid latitude and longitude inside the Philippines, or select a map point.";
            return;
        }
        setPoint(lat, lon, false);
        if (center) pickerGoogle ? (pickerMap.setCenter({lat, lng: lon}), pickerMap.setZoom(14)) : pickerMap.setView([lat, lon], 14);
    }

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
        cancelBarangayLookup();
        if (resource === "sites") clearLocationSuggestion();
        selectionVersion++;
        selected = record?.id ?? null;
        form.reset();
        saveResult.hidden = true;
        updateFile?.();
        clearErrors();
        byId("gbif-results")?.replaceChildren();
        if (byId("gbif-status")) byId("gbif-status").textContent = "";
        for (const input of form.elements) {
            if (input.name && record?.[input.name] != null
                    && !(resource === "sites" && ["municipality", "barangay"].includes(input.name))) {
                input.value = record[input.name];
            }
        }
        if (resource === "sites") setSiteLocationValues(record);
        heading.textContent = selected ? "Edit record #" + selected : addTitle;
        if (resource === "users") form.elements.password.required = selected === null;
        const reason = byId("correction-reason");
        if (reason) {
            reason.hidden = selected === null;
            form.elements.reason.disabled = selected === null;
            form.elements.reason.required = selected !== null;
        }
        editor.hidden = false;
        showCoordinatePicker(record);
        form.querySelector("input, select").focus();
        visitContext();
    }

    function showSaved(record, uploadError, wasEditing) {
        const message = byId("save-result-message");
        const links = byId("save-result-links");
        const label = {sites: "Planting site", batches: "Planting batch",
            visits: "Inspection", users: "Field Monitor"}[resource];
        const verb = wasEditing ? "updated" : {sites: "added", batches: "added",
            visits: "recorded", users: "added"}[resource];
        const title = `${label} ${verb} successfully`;
        const addLink = (href, label) => {
            const action = link(href, label);
            action.className = links.children.length ? "button secondary" : "button";
            links.append(action);
        };
        const route = (path, query) => path + "?" + new URLSearchParams(query);
        byId("save-result-title").textContent = title;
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
        showNotification(uploadError ? `${title}, but the photo was not saved.` : title,
            uploadError ? "warning" : "success");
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
                        const label = {sites: "Planting site", batches: "Planting batch",
                            visits: "Inspection", users: "Field Monitor"}[resource];
                        showNotification(`${label} deleted successfully.`);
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
        cancelBarangayLookup();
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
        const wasEditing = selected !== null;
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
            showSaved(result, uploadError, wasEditing);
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
        if (resource === "sites") await loadSiteLocationOptions();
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
const passwordToggle = byId("toggle-login-password");
if (passwordToggle) {
    const password = byId(passwordToggle.getAttribute("aria-controls"));
    passwordToggle.onclick = () => {
        const visible = password.type === "password";
        password.type = visible ? "text" : "password";
        passwordToggle.textContent = visible ? "Hide" : "Show";
        passwordToggle.setAttribute("aria-label", visible ? "Hide password" : "Show password");
        passwordToggle.setAttribute("aria-pressed", String(visible));
    };
}
if (byId("records")) recordsPage(byId("records"));
if (byId("print")) byId("print").onclick = () => window.print();
const notificationDismiss = byId("app-notification-dismiss");
if (notificationDismiss) notificationDismiss.onclick = () => {
    byId("app-notification").hidden = true;
    window.clearTimeout(notificationTimer);
};
const pageNotification = document.querySelector("[data-app-notification]");
if (pageNotification) {
    showNotification(pageNotification.dataset.appNotification, pageNotification.dataset.appNotificationKind);
    const param = pageNotification.dataset.appNotificationParam;
    if (param) {
        const url = new URL(location.href);
        url.searchParams.delete(param);
        history.replaceState(null, "", url.pathname + url.search + url.hash);
    }
}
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


const mapRoot = byId('planting-map');
if (mapRoot) initPangasinanMap(mapRoot);
