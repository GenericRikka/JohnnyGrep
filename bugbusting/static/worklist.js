"use strict";

const worklist = document.getElementById("live-worklist");
const countdown = document.getElementById("countdown");
const refreshError = document.getElementById("refresh-error");

function updateCountdown() {
    if (!countdown) return;
    const remaining = Math.ceil((Date.parse(countdown.dataset.start) - Date.now()) / 1000);
    if (!Number.isFinite(remaining)) return;
    if (remaining <= 0) {
        countdown.textContent = "Scheduled time reached — waiting for JohnnyGrep to open the session.";
        return;
    }
    const days = Math.floor(remaining / 86400);
    const hours = Math.floor(remaining / 3600) % 24;
    const minutes = Math.floor(remaining / 60) % 60;
    const seconds = remaining % 60;
    countdown.textContent = "Opens in " + (days ? days + "d " : "") +
        [hours, minutes, seconds].map(n => String(n).padStart(2, "0")).join(":");
}

async function refreshWorklist() {
    try {
        const response = await fetch(worklist.dataset.api, {
            cache: "no-store",
            headers: {"Accept": "application/json"}
        });
        if (response.status === 404 && !worklist.dataset.revision) {
            refreshError.hidden = true;
        } else {
            if (!response.ok) throw new Error("Unable to refresh worklist");
            const data = await response.json();
            if (data.revision !== worklist.dataset.revision) {
                window.location.reload();
                return;
            }
            refreshError.hidden = true;
        }
    } catch (error) {
        refreshError.hidden = false;
    }
    window.setTimeout(refreshWorklist, 5000);
}

updateCountdown();
window.setInterval(updateCountdown, 1000);
refreshWorklist();
