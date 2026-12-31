import morning from "../assets/armchairs-morning.webp";
import sunset from "../assets/armchairs.webp";
import night from "../assets/armchairs-night.webp";
import morningDesk from "../assets/tea-morning.webp";
import sunsetDesk from "../assets/tea.webp";
import nightDesk from "../assets/tea-night.webp";
import morningStamp from "../assets/stamp-morning.webp";
import sunsetStamp from "../assets/stamp-sunset.webp";
import nightStamp from "../assets/stamp-night.webp";
import { daylight } from "../utils/sessionView.js";

// Local wall time only. History needs thumbnails, never the full illustrations.
const rooms = {
  morning: { chairs: morning, desk: morningDesk, stamp: morningStamp },
  sunset: { chairs: sunset, desk: sunsetDesk, stamp: sunsetStamp },
  night: { chairs: night, desk: nightDesk, stamp: nightStamp },
};

export function roomAt(time = Date.now()) {
  return rooms[daylight(new Date(time))];
}
