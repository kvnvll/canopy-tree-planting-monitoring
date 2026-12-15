let leafletMarkerClusterPromise;

function loadLeafletMarkerCluster(L) {
    if (L.markerClusterGroup) return Promise.resolve(L);
    if (!leafletMarkerClusterPromise) {
        leafletMarkerClusterPromise = new Promise((resolve, reject) => {
            for (const href of [
                "https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css",
                "https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css"
            ]) {
                const css = document.createElement("link");
                css.rel = "stylesheet";
                css.href = href;
                document.head.append(css);
            }
            const script = document.createElement("script");
            script.nonce = document.querySelector("script[nonce]")?.nonce || "";
            script.src = "https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js";
            script.onload = () => L.markerClusterGroup
                ? resolve(L)
                : reject(new Error("The Leaflet marker-cluster plugin could not start."));
            script.onerror = () => reject(new Error("The Leaflet marker-cluster plugin could not load."));
            document.head.append(script);
        });
    }
    return leafletMarkerClusterPromise;
}

window.initPangasinanMap = async function (root) {
    const statusMessage = byId("map-status-message");
    const count = byId("map-site-count");
    const apiUrl = root.dataset.api;
    const demoMode = root.dataset.demo === "yes";
    const aliases = JSON.parse(root.dataset.localityAliases || "{}");
    const municipalityNames = JSON.parse(root.dataset.municipalities || "[]");
    const localities = new Set(municipalityNames.map(normalizeLocality));
    const labelStatus = value => ({
        healthy:"Healthy / Alive", moderate:"Warning / At Risk", danger:"Dead / Critical",
        no_data:"Unmonitored / No Data"
    }[value] || "Unmonitored / No Data");
    const displayCount = value => value == null ? "No data" : `${Number(value).toLocaleString()} seedlings`;
    let L, map, provinceGeometry, provinceLayer, municipalityLayer, markerCluster, selected = null;
    let markers = [], municipalities = [], activeTiles = null, hoverPopup = null, boundaryWarning = "";
    let refreshingSites = false, previousSitesResponse = null, previousRefreshFailed = false;

    function normalizeLocality(name) {
        const key = String(name || "").trim().toLowerCase().replace(/\s+/g, " ");
        return String(aliases[key] || key).toLowerCase().replace(/\s+city$/, "");
    }

    function setStatus(message, error = false) {
        statusMessage.textContent = boundaryWarning && !String(message).includes(boundaryWarning)
            ? `${message || ""} ${boundaryWarning}`.trim() : (message || "");
        statusMessage.classList.toggle("error", error);
    }

    function pointInRing(lng, lat, ring) {
        let inside = false;
        for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
            const [xi, yi] = ring[i];
            const [xj, yj] = ring[j];
            const cross = (lng - xi) * (yj - yi) - (lat - yi) * (xj - xi);
            if (Math.abs(cross) < 1e-10 && lng >= Math.min(xi, xj) && lng <= Math.max(xi, xj)
                    && lat >= Math.min(yi, yj) && lat <= Math.max(yi, yj)) return true;
            if ((yi > lat) !== (yj > lat) && lng < (xj - xi) * (lat - yi) / (yj - yi) + xi) {
                inside = !inside;
            }
        }
        return inside;
    }

    function inProvince(lng, lat) {
        if (!provinceGeometry) return false;
        const polygons = provinceGeometry.type === "Polygon" ? [provinceGeometry.coordinates]
            : provinceGeometry.type === "MultiPolygon" ? provinceGeometry.coordinates : [];
        return polygons.some(rings => pointInRing(lng, lat, rings[0])
            && !rings.slice(1).some(ring => pointInRing(lng, lat, ring)));
    }

    function municipalityInsideProvince(feature) {
        const geometry = feature.geometry;
        const polygons = geometry?.type === "Polygon" ? [geometry.coordinates]
            : geometry?.type === "MultiPolygon" ? geometry.coordinates : [];
        return polygons.some(rings => rings[0].some(([lng, lat]) => inProvince(lng, lat)));
    }

    async function fetchGeoJSON(metadataUrl) {
        const metadataResponse = await fetch(metadataUrl);
        if (!metadataResponse.ok) throw new Error("Boundary metadata could not be loaded.");
        const metadata = await metadataResponse.json();
        const geometryResponse = await fetch(metadata.simplifiedGeometryGeoJSON);
        if (!geometryResponse.ok) throw new Error("Boundary GeoJSON could not be loaded.");
        return geometryResponse.json();
    }

    function fitProvince() {
        if (!provinceLayer) return;
        map.fitBounds(provinceLayer.getBounds().pad(0.04), {padding:[28,28], maxZoom:9});
    }

    function findMunicipalityLayer(name) {
        const key = normalizeLocality(name);
        return municipalities.find(item => normalizeLocality(item.name) === key);
    }

    function focusMunicipality(name) {
        const found = findMunicipalityLayer(name);
        if (!found) return false;
        if (municipalityLayer) {
            municipalityLayer.setStyle({color:"#27764c", weight:1.15, opacity:0.78, fillOpacity:0});
        }
        found.layer.bringToFront();
        found.layer.setStyle({color:"#df8e16", weight:3, opacity:1});
        map.fitBounds(found.layer.getBounds().pad(0.12), {padding:[30,30], maxZoom:12});
        return true;
    }

    async function loadBoundaries() {
        const provinceData = await fetchGeoJSON(root.dataset.boundary);
        const provinceFeature = (provinceData.features || []).find(feature =>
            Object.values(feature.properties || {}).some(value => String(value).trim().toLowerCase() === "pangasinan"));
        if (!provinceFeature?.geometry) throw new Error("Pangasinan province boundary was not found.");
        provinceGeometry = provinceFeature.geometry;
        provinceLayer = L.geoJSON(provinceFeature, {
            style:{color:"#08783f", weight:3, opacity:0.95, fillColor:"#4c9e69", fillOpacity:0.06}
        }).addTo(map);
        fitProvince();
        map.setMaxBounds(provinceLayer.getBounds().pad(0.25));
        loadBasemap();

        try {
            const municipalityData = await fetchGeoJSON(root.dataset.municipalBoundary);
            const features = (municipalityData.features || []).filter(feature => {
                const name = feature.properties?.shapeName;
                return localities.has(normalizeLocality(name)) && municipalityInsideProvince(feature);
            });
            if (features.length) {
                municipalities = [];
                municipalityLayer = L.geoJSON({type:"FeatureCollection", features}, {
                    style:{color:"#27764c", weight:1.15, opacity:0.78, fillOpacity:0},
                    onEachFeature(feature, layer) {
                        const name = feature.properties.shapeName;
                        municipalities.push({name, layer});
                        layer.bindTooltip(name, {sticky:true, direction:"center", className:"map-municipality-label"});
                    }
                }).addTo(map);
                municipalityLayer.bringToFront();
                provinceLayer.bringToFront();
            } else {
                setStatus("Province outline loaded, but no matching municipal boundaries were returned.", true);
            }
        } catch (error) {
            boundaryWarning = `Municipal boundaries unavailable: ${error.message}`;
            setStatus(`Province outline loaded; ${boundaryWarning}`, true);
        }
    }

    function setTileLayer(layer) {
        if (activeTiles && map.hasLayer(activeTiles)) map.removeLayer(activeTiles);
        activeTiles = layer;
        activeTiles.addTo(map);
    }

    function loadBasemap() {
        const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom:19,
            attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a>'
        });
        const esri = L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
            maxZoom:19,
            attribution:'Tiles &copy; Esri &mdash; Source: Esri, DeLorme, NAVTEQ, TomTom, Intermap, increment P Corp., GEBCO, USGS, FAO, NPS, NRCAN, GeoBase, IGN, Kadaster NL, Ordnance Survey, Esri Japan, METI, Esri China (Hong Kong), swisstopo, MapmyIndia, &copy; OpenStreetMap contributors, and the GIS User Community'
        });
        let osmLoads = 0, osmErrors = 0, usingFallback = false;
        let fallbackTimer;
        const useFallback = () => {
            if (usingFallback) return;
            usingFallback = true;
            window.clearTimeout(fallbackTimer);
            setTileLayer(esri);
            setStatus("OpenStreetMap tiles failed; switched to Esri World Street Map.");
        };
        osm.on("tileload", () => {
            osmLoads++;
            if (!usingFallback) setStatus("OpenStreetMap basemap loaded.");
        });
        osm.on("tileerror", () => {
            osmErrors++;
            if (osmErrors >= 3 && osmErrors > osmLoads) useFallback();
        });
        esri.on("tileload", () => {
            if (usingFallback) setStatus("Esri World Street Map fallback loaded.");
        });
        esri.on("tileerror", () => {
            if (usingFallback) {
                setStatus("OpenStreetMap and Esri tiles are unavailable. Check your internet connection.", true);
            }
        });
        setTileLayer(osm);
        fallbackTimer = window.setTimeout(() => {
            if (!osmLoads) useFallback();
        }, 6000);
    }

    function demoSites(asOf, thresholds) {
        const examples = [
            {id:-1,name:"DEMO · Lingayen Grove",municipality:"Lingayen",latitude:16.0194,longitude:120.2298,planted:100,alive:85,dead:10,daysAgo:3,batch:1,species:"Narra"},
            {id:-2,name:"DEMO · Dagupan Riverside",municipality:"Dagupan City",latitude:16.0430,longitude:120.3330,planted:100,alive:62,dead:30,daysAgo:5,batch:2,species:"Molave"},
            {id:-3,name:"DEMO · Urdaneta Woodland",municipality:"Urdaneta City",latitude:15.9761,longitude:120.5710,planted:100,alive:35,dead:50,daysAgo:7,batch:3,species:"Narra"},
            {id:-4,name:"DEMO · Alaminos Coastal Site",municipality:"Alaminos City",latitude:16.1560,longitude:119.9810,planted:100,alive:null,dead:null,daysAgo:null,batch:4,species:"Agoho"}
        ];
        const anchor = new Date(`${byId("map-date").max}T12:00:00`);
        return examples.map(example => {
            const inspection = example.daysAgo == null ? null : new Date(anchor);
            if (inspection) inspection.setDate(inspection.getDate() - example.daysAgo);
            const eligible = inspection && inspection.toISOString().slice(0, 10) <= asOf;
            const alive = eligible ? example.alive : null;
            const dead = eligible ? example.dead : null;
            const rate = alive == null ? null : alive * 100 / example.planted;
            return {
                id:example.id,name:example.name,municipality:example.municipality,
                barangay:"Illustrative municipality reference point",province:"Pangasinan",
                latitude:example.latitude,longitude:example.longitude,planted:example.planted,
                alive,dead,unaccounted:eligible ? example.planted - alive - dead : null,
                survival_rate:rate,status:rate == null ? "no_data" : rate >= thresholds.healthy ? "healthy"
                    : rate >= thresholds.warning ? "moderate" : "danger",
                batches:[-example.batch],batch_names:[`Demo ${example.species} batch`],
                latest_inspection:eligible ? inspection.toISOString().slice(0,10) : null,
                field_monitor:eligible ? "Demo field monitor" : null,demo:true
            };
        });
    }

    function updateCard(site) {
        selected = site;
        const card = byId("map-site-card");
        card.hidden = !site;
        if (!site) return;
        byId("map-card-title").textContent = site.name;
        byId("map-card-place").textContent = [site.barangay,site.municipality,site.province].filter(Boolean).join(", ");
        byId("map-card-coordinates").textContent = site.demo
            ? `${site.latitude.toFixed(5)}, ${site.longitude.toFixed(5)} · illustrative demo point`
            : `${site.latitude.toFixed(6)}, ${site.longitude.toFixed(6)}`;
        byId("map-card-rate").textContent = site.survival_rate == null ? "No data" : `${site.survival_rate.toFixed(1)}%`;
        byId("map-card-status").textContent = labelStatus(site.status);
        byId("map-card-planted").textContent = displayCount(site.planted);
        byId("map-card-alive").textContent = displayCount(site.alive);
        byId("map-card-dead").textContent = displayCount(site.dead);
        byId("map-card-unaccounted").textContent = displayCount(site.unaccounted);
        byId("map-card-inspection").textContent = site.latest_inspection || "No eligible report";
        byId("map-card-monitor").textContent = site.field_monitor || "Unassigned";
        const progress = byId("map-card-progress");
        progress.value = site.survival_rate == null ? 0 : site.survival_rate;
        progress.setAttribute("aria-valuetext", site.survival_rate == null
            ? "No monitoring data" : `${site.survival_rate.toFixed(1)} percent survival`);
        progress.textContent = site.survival_rate == null ? "No data" : `${site.survival_rate.toFixed(1)}% survival`;
        const detailsLink = byId("map-card-link");
        detailsLink.href = site.demo ? "#" : `/sites/${site.id}`;
        detailsLink.textContent = site.demo ? "Demo example — not a saved site" : "View full site details →";
        detailsLink.setAttribute("aria-disabled", site.demo ? "true" : "false");
        detailsLink.classList.toggle("is-disabled", Boolean(site.demo));
    }

    function markerElement(site) {
        const button = make("button");
        button.type = "button";
        button.className = `map-tree-marker ${site.status}`;
        button.setAttribute("aria-label", `${site.name}, ${labelStatus(site.status)}, ${site.survival_rate == null
            ? "no survival data" : `${site.survival_rate.toFixed(1)} percent survival`}`);
        const icon = make("span");
        icon.className = "map-tree-icon";
        icon.innerHTML = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2 7 8h3L5 14h5l-2 5h8l-2-5h5l-5-6h3z"/><path d="M11 18h2v4h-2z"/></svg>';
        const label = make("span", site.survival_rate == null ? "N/A" : `${site.survival_rate.toFixed(0)}%`);
        button.append(icon, label);
        return button;
    }

    function updateFilters() {
        if (!map) return;
        const query = byId("map-search").value.trim().toLocaleLowerCase();
        const municipality = byId("map-municipality").value;
        const status = byId("map-status-filter").value;
        const batch = byId("map-batch").value;
        for (const item of markers) {
            const text = [item.site.name,item.site.municipality,item.site.barangay,...(item.site.batch_names || [])]
                .join(" ").toLocaleLowerCase();
            const matches = (!query || text.includes(query))
                && (!municipality || normalizeLocality(item.site.municipality) === normalizeLocality(municipality))
                && (!status || item.site.status === status)
                && (!batch || (item.site.batches || []).includes(Number(batch)));
            if (matches && !markerCluster.hasLayer(item.marker)) markerCluster.addLayer(item.marker);
            if (!matches && markerCluster.hasLayer(item.marker)) markerCluster.removeLayer(item.marker);
            item.element.hidden = !matches;
        }
        if (selected && query && ![selected.name,selected.municipality,selected.barangay,...(selected.batch_names || [])]
                .join(" ").toLocaleLowerCase().includes(query)) updateCard(null);
        const selectedExcluded = selected && ((municipality && selected.municipality !== municipality)
                || (status && selected.status !== status)
                || (batch && !(selected.batches || []).includes(Number(batch))));
        if (selectedExcluded) updateCard(null);
        if (municipality) focusMunicipality(municipality);
        else if (municipalityLayer) municipalityLayer.setStyle({color:"#27764c", weight:1.15, opacity:0.78, fillOpacity:0});
    }

    function createMarkers() {
        markerCluster.clearLayers();
        markers = [];
        const unmapped = [];
        let validCount = 0;
        for (const site of sites) {
            const hasCoordinates = site.latitude != null && site.longitude != null
                && String(site.latitude).trim() !== "" && String(site.longitude).trim() !== ""
                && Number.isFinite(Number(site.latitude)) && Number.isFinite(Number(site.longitude));
            const latitude = hasCoordinates ? Number(site.latitude) : null;
            const longitude = hasCoordinates ? Number(site.longitude) : null;
            if (!hasCoordinates || !inProvince(longitude, latitude)) {
                unmapped.push({site, reason:!hasCoordinates ? "No saved GPS coordinates" : "Coordinates fall outside Pangasinan"});
                continue;
            }
            validCount++;
            const element = markerElement(site);
            const icon = L.divIcon({
                className:"map-leaflet-marker",
                html:element,
                iconSize:[48,60],
                iconAnchor:[24,58]
            });
            const marker = L.marker([latitude,longitude], {icon, riseOnHover:true, title:site.name});
            marker.on("click", () => updateCard(site));
            marker.on("mouseover", () => {
                const preview = make("div");
                preview.className = "map-hover-card";
                preview.append(
                    make("span", site.name),
                    make("small", `${site.municipality} · ${site.survival_rate == null
                        ? "No report data" : `${site.survival_rate.toFixed(1)}% survival`}`)
                );
                hoverPopup = L.popup({closeButton:false, autoPan:false, offset:[0,-24]})
                    .setLatLng([latitude,longitude]).setContent(preview).openOn(map);
            });
            marker.on("mouseout", () => {
                if (hoverPopup) map.closePopup(hoverPopup);
                hoverPopup = null;
            });
            markers.push({site,marker,element,latitude,longitude});
            markerCluster.addLayer(marker);
        }
        const list = byId("map-unlocated-list");
        list.replaceChildren();
        for (const {site,reason} of unmapped) {
            const item = make("li");
            const href = root.dataset.admin === "yes"
                ? `/records/sites?edit=${encodeURIComponent(site.id)}` : `/sites/${site.id}`;
            const label = `${site.name} · ${site.municipality} · ${reason}`;
            item.append(site.demo ? make("span", `${site.name} · ${site.municipality} · ${reason}`)
                : link(href, label));
            list.append(item);
        }
        byId("map-unlocated").hidden = unmapped.length === 0;
        byId("map-location-warning").hidden = unmapped.length === 0 || demoMode;
        byId("map-unmapped-count").textContent = unmapped.length;
        byId("map-stat-total").textContent = sites.length;
        byId("map-stat-located").textContent = validCount;
        count.textContent = `${sites.length} sites · ${validCount} mapped`;
        if (demoMode) {
            byId("map-stat-total").nextElementSibling.textContent = "Demo examples";
            byId("map-stat-located").nextElementSibling.textContent = "Mapped examples";
            count.textContent = `${sites.length} presentation examples · not saved`;
        }
        if (selected) {
            const refreshed = sites.find(site => site.id === selected.id);
            if (refreshed) updateCard(refreshed);
            else updateCard(null);
        }
        updateFilters();
    }

    async function refreshSites() {
        if (refreshingSites) return;
        refreshingSites = true;
        try {
            const asOf = byId("map-date").value;
            const response = await fetch(`${apiUrl}?as_of=${encodeURIComponent(asOf)}`, {
                headers:{Accept:"application/json"}
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || "Planting sites could not be loaded.");
            const nextSites = demoMode ? demoSites(data.as_of, data.thresholds || {healthy:70,warning:50}) : data.sites;
            const responseKey = JSON.stringify({
                asOf:data.as_of,sites:nextSites,summary:data.summary,thresholds:data.thresholds
            });
            if (responseKey === previousSitesResponse && !previousRefreshFailed) return;
            const unchanged = responseKey === previousSitesResponse;
            sites = nextSites;
            if (unchanged) {
                previousRefreshFailed = false;
                setStatus(demoMode
                    ? `Presentation demo · illustrative municipality points · report cutoff ${data.as_of}.`
                    : `Report cutoff: ${data.as_of}.`);
                return;
            }
            const municipality = byId("map-municipality");
            const selectedMunicipality = municipality.value;
            municipality.replaceChildren(new Option("All municipalities", ""));
            municipalityNames
                .sort((a,b) => a.localeCompare(b))
                .forEach(name => municipality.add(new Option(name,name)));
            municipality.value = selectedMunicipality;
            const batchFilter = byId("map-batch");
            const selectedBatch = batchFilter.value;
            batchFilter.replaceChildren(new Option("All planting batches", ""));
            const batches = new Map();
            for (const site of sites) {
                (site.batches || []).forEach((id,index) => batches.set(String(id), site.batch_names?.[index] || `Batch #${id}`));
            }
            [...batches].sort((a,b) => a[1].localeCompare(b[1]))
                .forEach(([id,name]) => batchFilter.add(new Option(`${name} · #${id}`,id)));
            batchFilter.value = selectedBatch;
            const summary = demoMode ? {
                sites:sites.length,
                healthy:sites.filter(site => site.status === "healthy").length,
                moderate:sites.filter(site => site.status === "moderate").length,
                danger:sites.filter(site => site.status === "danger").length,
                no_data:sites.filter(site => site.status === "no_data").length
            } : data.summary;
            if (data.thresholds) {
                byId("map-status-filter").options[1].text = `Healthy / Alive · ${data.thresholds.healthy}%+`;
                byId("map-status-filter").options[2].text = `Warning / At Risk · ${data.thresholds.warning}–${data.thresholds.healthy - 0.01}%`;
                byId("map-status-filter").options[3].text = `Dead / Critical · Below ${data.thresholds.warning}%`;
            }
            byId("map-stat-healthy").textContent = summary.healthy;
            byId("map-stat-moderate").textContent = summary.moderate;
            byId("map-stat-danger").textContent = summary.danger;
            byId("map-stat-no-data").textContent = summary.no_data;
            if (demoMode) {
                byId("map-stat-total").nextElementSibling.textContent = "Demo examples";
                byId("map-stat-located").nextElementSibling.textContent = "Mapped examples";
                setStatus(`Presentation demo · illustrative municipality points · report cutoff ${data.as_of}.`);
            } else {
                byId("map-stat-total").nextElementSibling.textContent = "Total registered";
                byId("map-stat-located").nextElementSibling.textContent = "Valid Pangasinan coordinates";
                setStatus(`Report cutoff: ${data.as_of}.`);
            }
            createMarkers();
            previousSitesResponse = responseKey;
            previousRefreshFailed = false;
        } catch (error) {
            previousRefreshFailed = true;
            setStatus(error.message, true);
        } finally {
            refreshingSites = false;
        }
    }

    try {
        L = await loadLeaflet();
        await loadLeafletMarkerCluster(L);
        map = L.map("map-canvas", {minZoom:6, maxZoom:18, zoomControl:true, attributionControl:true});
        markerCluster = L.markerClusterGroup({
            maxClusterRadius:42,
            disableClusteringAtZoom:14,
            spiderfyOnMaxZoom:true,
            showCoverageOnHover:false
        }).addTo(map);
        map.on("click", () => updateCard(null));
        await loadBoundaries();
        await refreshSites();

        for (const id of ["map-municipality","map-status-filter","map-batch"]) {
            byId(id).addEventListener("change", updateFilters);
        }
        byId("map-search").addEventListener("input", () => {
            updateFilters();
            const query = byId("map-search").value.trim().toLocaleLowerCase();
            if (!query) return;
            const found = markers.find(item => [item.site.name,item.site.municipality,item.site.barangay,...(item.site.batch_names || [])]
                .join(" ").toLocaleLowerCase().includes(query));
            if (found) {
                map.flyTo([found.latitude,found.longitude], 14);
                updateCard(found.site);
                return;
            }
            const municipality = municipalities.find(item => normalizeLocality(item.name).includes(normalizeLocality(query)));
            if (municipality) map.fitBounds(municipality.layer.getBounds().pad(0.12), {padding:[30,30], maxZoom:12});
        });
        byId("map-municipality").addEventListener("change", () => {
            const name = byId("map-municipality").value;
            if (name) focusMunicipality(name);
            else fitProvince();
        });
        byId("map-date").addEventListener("change", refreshSites);
        byId("map-clear").addEventListener("click", () => {
            byId("map-search").value = "";
            byId("map-municipality").value = "";
            byId("map-status-filter").value = "";
            byId("map-batch").value = "";
            updateFilters();
            fitProvince();
            updateCard(null);
        });
        byId("map-fit-province").addEventListener("click", fitProvince);
        byId("map-fit-sites").addEventListener("click", () => {
            const bounds = L.latLngBounds(markers.map(item => item.marker.getLatLng()));
            if (bounds.isValid()) map.fitBounds(bounds.pad(0.12), {padding:[36,36], maxZoom:14});
            else setStatus("There are no mapped planting sites to fit.", true);
        });
        byId("map-card-close").addEventListener("click", () => updateCard(null));
        byId("map-card-link").addEventListener("click", event => {
            if (selected?.demo) event.preventDefault();
        });
        const refreshWhenVisible = () => {
            if (document.visibilityState === "visible") refreshSites();
        };
        window.setInterval(refreshWhenVisible, 5000);
        document.addEventListener("visibilitychange", refreshWhenVisible);
        window.addEventListener("focus", refreshWhenVisible);
        window.setTimeout(() => map.invalidateSize(), 100);
    } catch (error) {
        count.textContent = "Map unavailable";
        setStatus(error.message, true);
    }
};
