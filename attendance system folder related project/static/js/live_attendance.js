const byId = id => document.getElementById(id);
const video = byId("camera");
const canvas = byId("captureCanvas");
const context = canvas.getContext("2d");
const stage = byId("stage");
const startButton = byId("startCamera");
const stopButton = byId("stopCamera");
const statusText = byId("status");
const studentInfo = byId("studentInfo");
const faceBox = byId("faceBox");
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;

const TONES = {
    ATTENDANCE_MARKED: "good", ALREADY_MARKED: "good", MARKED_LATE: "warn",
    TURN_LEFT: "warn", TURN_RIGHT: "warn", UNKNOWN: "bad", NOT_ENROLLED: "bad",
    NO_CLASS_TODAY: "bad", MARKED_ABSENT: "bad", MULTIPLE_FACES: "bad"
};
const SAVED = ["ATTENDANCE_MARKED", "MARKED_LATE"];

let stream = null;
let timer = null;
let busy = false;
let audio = null;
const marked = new Set();

function post(url, body) {
    return fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
        body: JSON.stringify(body)
    });
}

function show(message, student, result = {}) {
    statusText.textContent = message;
    // Always rewritten, so an earlier student's details never stay on screen.
    studentInfo.textContent = student || "";
    stage.dataset.tone = TONES[result.status] || "";
    byId("arrowLeft").hidden = result.status !== "TURN_LEFT";
    byId("arrowRight").hidden = result.status !== "TURN_RIGHT";
    byId("success").hidden = !SAVED.includes(result.status);
    byId("progressBar").style.width = `${Math.round((result.progress || 0) * 100)}%`;
    faceBox.hidden = !result.box;
    if (result.box) {
        const [x, y, width, height] = result.box;
        // The preview is mirrored, so the box is mirrored too.
        Object.assign(faceBox.style, {
            left: `${(1 - x - width) * 100}%`, top: `${y * 100}%`,
            width: `${width * 100}%`, height: `${height * 100}%`
        });
    }
}

function beep() {
    if (!byId("soundToggle").checked || !audio) return;
    const tone = audio.createOscillator();
    const volume = audio.createGain();
    tone.frequency.value = 880;
    volume.gain.setValueAtTime(0.15, audio.currentTime);
    volume.gain.exponentialRampToValueAtTime(0.001, audio.currentTime + 0.25);
    tone.connect(volume).connect(audio.destination);
    tone.start();
    tone.stop(audio.currentTime + 0.25);
}

// Spoken by the computer itself, so it needs no internet.
function greet(result) {
    if (!byId("voiceToggle").checked || !window.speechSynthesis) return;
    const first = (result.name || "").split(" ")[0];
    const words = new SpeechSynthesisUtterance(result.status === "MARKED_LATE"
        ? `Welcome, ${first}. You are marked late.`
        : `Welcome, ${first}. You're on time.`);
    words.voice = speechSynthesis.getVoices().find(v => v.localService && v.lang.startsWith("en")) || null;
    words.lang = "en-GB";
    speechSynthesis.speak(words);
}

// The door screen shows how many of the class are in.
async function updateDoorCount() {
    const counter = byId("doorCount");
    if (!counter) return;
    try {
        const response = await fetch("/live-status");
        const data = await response.json();
        counter.textContent = `${data.present} of ${data.total} present`;
    } catch (error) {
        console.log("Count not updated:", error);
    }
}
updateDoorCount();
if (byId("doorCount")) setInterval(updateDoorCount, 10000);

function addToSession(result) {
    if (marked.has(result.registration_number)) return;
    marked.add(result.registration_number);
    byId("sessionEmpty")?.remove();
    const item = document.createElement("li");
    const name = document.createElement("strong");
    name.textContent = result.name || result.registration_number;
    const badge = document.createElement("span");
    const late = result.status === "MARKED_LATE";
    badge.className = `badge ${late ? "late" : "present"}`;
    badge.textContent = `${late ? "Late" : "Present"} ${new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`;
    item.append(name, badge);
    byId("sessionList").prepend(item);
    byId("sessionCount").textContent = `${marked.size} marked`;
    beep();
    greet(result);
    updateDoorCount();
}

async function sendFrame() {
    if (!stream || !video.videoWidth || busy) return;
    busy = true;

    try {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        context.drawImage(video, 0, 0);

        const response = await post("/process-frame", { image: canvas.toDataURL("image/jpeg", 0.8) });
        const result = await response.json();

        if (!stream || !result.message) return;
        const student = result.registration_number
            ? [result.name, result.registration_number].filter(Boolean).join(" - ")
            : "";
        show(result.message, student, result);
        if (SAVED.includes(result.status)) addToSession(result);
    } catch (error) {
        show("Cannot reach the server.");
    } finally {
        busy = false;
    }
}

video.addEventListener("loadedmetadata", () => {
    stage.style.aspectRatio = `${video.videoWidth} / ${video.videoHeight}`;
});

startButton.addEventListener("click", async () => {
    startButton.disabled = true;
    try {
        audio = audio || new AudioContext();
        stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
        video.srcObject = stream;
        byId("idle").hidden = true;
        stopButton.disabled = false;
        show("Camera started. Looking for a face...");
        timer = setInterval(sendFrame, 400);
    } catch (error) {
        startButton.disabled = false;
        show("Camera access failed: " + error.message);
    }
});

stopButton.addEventListener("click", async () => {
    clearInterval(timer);
    stream.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    byId("idle").hidden = false;
    startButton.disabled = false;
    stopButton.disabled = true;
    show("Camera stopped.");

    try {
        await post("/stop-attendance", {});
    } catch (error) {
        console.log("Session reset failed:", error);
    }
});
