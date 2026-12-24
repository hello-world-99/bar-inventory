/**
 * Screenshots of the Help page, taken by frontend/scripts/help/shots.mjs from the demo install that
 * frontend/scripts/help/seed.py fills with made-up data (see frontend/scripts/help/README.md). Imported, so Vite puts
 * each into /assets/ with a hash in its name (never inlined: all are over 4 KB) and the build fails if one is missing.
 */
import menu from "./img/menu.webp";
import dashboard from "./img/dashboard.webp";
import stock from "./img/stock.webp";
import pos from "./img/pos.webp";
import count from "./img/count.webp";
import reports from "./img/reports.webp";
import shopping from "./img/shopping.webp";
import delivery from "./img/delivery.webp";
import reverse from "./img/reverse.webp";
import myHours from "./img/myHours.webp";
import team from "./img/team.webp";
import users from "./img/users.webp";
import settings from "./img/settings.webp";

export type ImageKey = "menu" | "dashboard" | "stock" | "pos" | "count" | "reports" | "shopping" | "delivery" | "reverse" | "myHours" | "team" | "users" | "settings";

export interface HelpImage {
  src: string;
  w: number;
  h: number;
  alt: string;
}

const PC = { w: 1200, h: 760 };
const PHONE = { w: 390, h: 780 };

export const images: Record<ImageKey, HelpImage> = {
  menu: { src: menu, ...PHONE, alt: "The menu on a phone, signed in as staff" },
  dashboard: { src: dashboard, ...PC, alt: "The dashboard" },
  stock: { src: stock, ...PC, alt: "A site's stock" },
  pos: { src: pos, ...PC, alt: "POS reports: upload form and the list of days" },
  count: { src: count, ...PHONE, alt: "A stock count in progress on a phone" },
  reports: { src: reports, ...PC, alt: "Count reports" },
  shopping: { src: shopping, ...PHONE, alt: "The shopping checklist on a phone" },
  delivery: { src: delivery, ...PC, alt: "A new delivery" },
  reverse: { src: reverse, ...PC, alt: "A delivery with its Reverse button" },
  myHours: { src: myHours, ...PHONE, alt: "My hours on a phone" },
  team: { src: team, ...PC, alt: "The team's hours for a week" },
  users: { src: users, ...PC, alt: "Users" },
  settings: { src: settings, ...PC, alt: "Settings" },
};
