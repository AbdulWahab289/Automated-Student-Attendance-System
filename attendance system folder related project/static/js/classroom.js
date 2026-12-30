// Keeps the 3D room, the counts and the seat list in step with today's records.
// Without WebGL the counts and lists still show everything.
import { createRoom } from "./room.js";

const host = document.getElementById("room");
const seatList = document.getElementById("seatList");
let room = null, failed = false;

function show(data) {
    const students = data.students.map(student => ({ ...student, photo: `/students/${student.id}/photo` }));
    const number = status => students.filter(student => student.status === status).length;
    const counts = {
        present: number("Present") + number("Late"),
        late: number("Late"),
        absent: number("Absent"),
        waiting: students.filter(student => !student.status).length,
    };
    counts.percent = `${data.total ? Math.round(counts.present * 100 / data.total) : 0}%`;
    document.querySelectorAll("[data-count]").forEach(item => item.textContent = counts[item.dataset.count]);
    const detail = data.total ? `${data.present} of ${data.total} present today` : "No students yet";
    const roomCount = document.getElementById("roomCount");
    if (roomCount) roomCount.textContent = detail;
    seatList?.replaceChildren(...students.map(student => {
        const item = document.createElement("li");
        const name = document.createElement("span");
        const badge = document.createElement("span");
        name.textContent = student.name;
        badge.className = `badge ${(student.status || "").toLowerCase()}`;
        badge.textContent = student.status || "Not yet";
        item.append(name, badge);
        return item;
    }));
    if (room) return room.update(students, data.course, detail);
    if (failed) return;
    try {
        room = createRoom(host, { students, title: data.course, detail });
        host.classList.add("live");
    } catch (error) {
        failed = true;
        host.classList.add("flat");
        console.log("3D view not available:", error.message);
    }
}

async function refresh() {
    try {
        show(await (await fetch("/live-status")).json());
    } catch (error) {
        console.log("Classroom not updated:", error.message);
    }
}

refresh();
setInterval(refresh, 4000);
