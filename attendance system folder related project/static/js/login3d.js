// The classroom on the sign-in page. It shows no student data, and the photograph stays without WebGL.
import { createRoom } from "./room.js";

const host = document.getElementById("room");
try {
    createRoom(host, { title: "AttendEase", detail: "Attendance by face", sway: true });
    host.classList.add("live");
} catch (error) {
    console.log("3D view not available:", error.message);
}
