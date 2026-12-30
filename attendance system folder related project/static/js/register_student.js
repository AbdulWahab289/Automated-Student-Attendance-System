const needed = Number(document.currentScript.dataset.needed);
const csrfToken = document.querySelector('meta[name="csrf-token"]').content;
const byId = id => document.getElementById(id);
const form = byId("registrationForm");
const video = byId("camera");
const canvas = byId("captureCanvas");
const context = canvas.getContext("2d");
const stopButton = byId("stopCamera");
const registerButton = byId("registerStudent");
const startButton = form.querySelector("button[type=submit]");
const statusText = byId("captureStatus");
const message = byId("message");

let stream = null;
let timer = null;
let images = [];

function setStep(current) {
    [1, 2, 3].forEach(n => byId(`step${n}`).toggleAttribute("aria-current", false));
    byId(`step${current}`).setAttribute("aria-current", "step");
}

function showProgress() {
    byId("captureCount").textContent = `${images.length} / ${needed}`;
    byId("progressBar").style.width = `${(images.length / needed) * 100}%`;
}

function pose() {
    const third = needed / 3;
    if (images.length < third) return ["Look straight at the camera", ""];
    if (images.length < 2 * third) return ["Slowly turn your head to YOUR LEFT, then back", "Left"];
    return ["Slowly turn your head to YOUR RIGHT, then back", "Right"];
}

function guide() {
    const [text, side] = stream ? pose() : ["", ""];
    if (stream) statusText.textContent = text;
    byId("arrowLeft").hidden = side !== "Left";
    byId("arrowRight").hidden = side !== "Right";
}

function stopCapture() {
    clearInterval(timer);
    timer = null;
    stream?.getTracks().forEach(track => track.stop());
    stream = null;
    video.srcObject = null;
    byId("idle").hidden = false;
    startButton.disabled = false;
    stopButton.disabled = true;
    guide();
}

function capture() {
    if (!stream || video.readyState < 2) return;
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    context.drawImage(video, 0, 0);
    images.push(canvas.toDataURL("image/jpeg", 0.9));
    showProgress();
    guide();

    if (images.length >= needed) {
        stopCapture();
        setStep(3);
        statusText.textContent = `${needed} photos captured.`;
        registerButton.disabled = false;
        registerButton.focus();
    }
}

form.addEventListener("submit", async event => {
    event.preventDefault();
    if (!byId("consent").checked) {
        message.textContent = "Tick the consent box first.";
        return;
    }
    stopCapture();
    images = [];
    showProgress();
    registerButton.disabled = true;
    startButton.disabled = true;
    message.textContent = "";

    try {
        stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
        video.srcObject = stream;
        byId("idle").hidden = true;
        stopButton.disabled = false;
        setStep(2);
        guide();
        timer = setInterval(capture, 700);
    } catch (error) {
        startButton.disabled = false;
        message.textContent = "Camera access failed: " + error.message;
    }
});

stopButton.addEventListener("click", () => {
    stopCapture();
    setStep(1);
    statusText.textContent = "Camera stopped.";
});

registerButton.addEventListener("click", async () => {
    registerButton.disabled = true;
    message.textContent = "Registering...";

    try {
        const response = await fetch("/register-student", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrfToken },
            body: JSON.stringify({
                name: byId("studentName").value,
                registration_number: byId("registrationNumber").value,
                images: images
            })
        });
        const result = await response.json();
        message.textContent = result.message;

        if (result.success) {
            images = [];
            form.reset();
            statusText.textContent = "Registration completed.";
        } else {
            setStep(1);
            statusText.textContent = "Press Start face capture to try again.";
        }
    } catch (error) {
        message.textContent = "Registration failed. Check the connection and try again.";
        registerButton.disabled = false;
    }
});
