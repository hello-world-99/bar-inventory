import type { TFunction } from "i18next";
import type { Permission } from "@/lib/types";
import type { ImageKey } from "./images";

/**
 * The Help page's guide (owner, agent-room replies 528, 532; plan 529 with the reviewer's corrections 530, 533).
 * Every section and item names the permissions that show it (any of them; none = everyone), so a role sees only
 * what it can do and the guide follows ROLE_PERMISSIONS by itself. Button names come from en.json through t(), so a
 * renamed button cannot leave the guide wrong. Each section says in a comment which code its rules come from: change
 * that code, check the text.
 */
export interface HelpItem {
  id: string;
  title: string;
  perm?: Permission[];
  without?: Permission[]; // hidden from whoever has any of these (the staff's version of a manager's item)
  steps?: string[]; // numbered
  text?: string[]; // plain paragraphs
  note?: string; // grey
  img?: ImageKey;
}

export interface HelpSection {
  id: string;
  title: string;
  perm?: Permission[];
  items: HelpItem[];
}

const q = (s: string) => `“${s}”`;

export function helpSections(t: TFunction): HelpSection[] {
  return [
    {
      // Layout.tsx (menu, sign out, unsent counts), ChangePassword.tsx, settings.business_day_starts_at, lib/countQueue.ts
      id: "start",
      title: "Getting started",
      items: [
        {
          id: "sign-in",
          title: "Signing in",
          steps: [
            "Sign in with the username and password the admin gave you.",
            `Change the password at once: open the menu, ${q(t("auth.changePassword"))}. It needs ${t("auth.passwordRule").toLowerCase()} Your other devices are signed out.`,
            `Forgot it? The admin sets a new one for you.`,
          ],
        },
        {
          id: "menu",
          title: "The menu",
          text: [
            "On a phone the menu opens with the ☰ button at the top left; on a computer it is always on the left.",
            `${q(t("nav.storage"))} lists each site (HQ, C2): its stock and products. The other groups are below. You see only the pages your role can use.`,
          ],
          img: "menu",
        },
        {
          id: "business-day",
          title: "The business day",
          text: [
            "The business day runs from 06:00 to 06:00 the next morning (Settings). Sales, counts and the shopping list after midnight still belong to the evening before.",
            "Work hours have a day of their own, the hours day, from 12:00 to 12:00: see Work hours.",
          ],
        },
        {
          id: "offline",
          title: "Weak network during a count",
          perm: ["inventory_count"],
          text: [
            "A number you count is kept on the phone until the server has it (“Not sent yet”). It is sent as soon as the network is back, while the count is open.",
            `If you sign out while some are not sent, the app warns you (${q(t("auth.unsentTitle"))}). Stay signed in, or they wait on that phone until you sign in again and open that count.`,
          ],
        },
      ],
    },
    {
      // DashboardPage.tsx, SitePage.tsx, StockPage.tsx, ProductsPage.tsx (low stock = at or below the minimum)
      id: "stock",
      title: "Dashboard and stock",
      perm: ["view"],
      items: [
        {
          id: "dashboard",
          title: t("nav.dashboard"),
          text: [
            "The first page: products running out, low stock (red), counts in progress and the latest activity at every site.",
          ],
          img: "dashboard",
        },
        {
          id: "site",
          title: "A site's stock and products",
          text: [
            `Open a site under ${q(t("nav.storage"))}. ${q(t("nav.stock"))} shows what is at its bar and its kitchen; ${q(t("nav.products"))} lists the products with their minimum. Red = ${t("products.minStockHint").replace(/\.$/, "").toLowerCase()}.`,
            `The kitchen also has ${q(t("daily.tab"))}: see Counting.`,
          ],
          img: "stock",
        },
      ],
    },
    {
      // sales/SalesPage.tsx, SalesReportPage.tsx (post_write_off, reverse_document); services/sales.py
      id: "pos",
      title: "POS reports (Excel)",
      perm: ["post_write_off"],
      items: [
        {
          id: "upload",
          title: "Upload the day's sales",
          steps: [
            `Export the “sales by item” report from the POS as .xlsx, as it comes.`,
            `Open ${q(t("nav.sales"))}, choose the site and the sales day (by default the previous business day), choose the file and press ${q(t("sales.upload"))}.`,
            `Check the report: what the bar and the kitchen used. Then press ${q(t("sales.writeOff"))}: the usage is taken off the stock.`,
          ],
          note: "Upload the file before you count: a count compares with what the stock should be after the day's sales.",
          img: "pos",
        },
        {
          id: "no-norm",
          title: "Items without a norm",
          text: [
            "A sold item the app does not know yet (a new dish or cocktail) has no norm: what one sold unit uses. The report lists such items; tick the box to write off the rest without them.",
          ],
        },
        {
          id: "no-norm-staff",
          title: "Who sets norms",
          without: ["manage_catalog"],
          text: [`Norms are set by a manager or the admin under ${q(t("nav.posItems"))}. Tell them about a new item.`],
        },
        {
          id: "correct",
          title: "A wrong file or a wrong day",
          perm: ["reverse_document"],
          text: [
            `Before writing off: ${q(t("sales.discard"))}. After: ${q(t("sales.voidAndReimport"))} gives the stock back and lets you upload the day again; ${q(t("sales.editUsage"))} corrects single quantities.`,
          ],
        },
      ],
    },
    {
      // inventory/InventoryListPage.tsx, InventoryCountPage.tsx (inventory_count, inventory_review), DailyCountTab.tsx:65 (today only, inventory_count), CountReports.tsx:26 (manual_write_off)
      id: "counting",
      title: "Counting",
      perm: ["inventory_count", "inventory_review", "view"],
      items: [
        {
          id: "count",
          title: "A stock count",
          perm: ["inventory_count"],
          steps: [
            `Open ${q(t("nav.inventory"))}, choose the place (a bar or a kitchen) and press ${q(t("inventory.start"))}. Other work goes on during the count.`,
            `Type what you see in each row; Enter saves it and goes to the next. Bottles: full bottles plus the open one in ml; packs: full packs plus grams.`,
            `${t("inventory.addHint")}`,
            `Several people can count the same place at once, each on their phone.`,
          ],
          img: "count",
        },
        {
          id: "complete",
          title: "Completing or cancelling a count",
          perm: ["inventory_review"],
          steps: [
            `Check ${q(t("inventory.filter.diff"))}: recount anything that looks wrong.`,
            `Press ${q(t("inventory.complete"))}. ${t("inventory.completeExplain")}`,
            `${q(t("inventory.cancel"))}: ${t("inventory.cancelExplain").toLowerCase()}`,
          ],
          note: "Expected quantities are shown to everyone who counts: the setting that would hide them has no effect at the moment.",
        },
        {
          id: "daily",
          title: "The kitchen's evening count",
          perm: ["inventory_count"],
          steps: [
            `Open the site, ${q(t("daily.tab"))}, after the kitchen closes, and press ${q(t("daily.start"))}.`,
            `Count what is left. Only tonight's count can be entered; past days are for reading.`,
            `Once the POS file of the day is uploaded, Used is compared with it; a red line differs by more than the percent set in Settings.`,
          ],
        },
        {
          id: "reports",
          title: t("nav.countReports"),
          perm: ["view"],
          text: [
            `Every completed count, with the lines that differ from the expected. Write why a line differs, so the next person knows.`,
          ],
          img: "reports",
        },
        {
          id: "write-off",
          title: "Writing off spoilage, breakage, staff use",
          perm: ["manual_write_off"],
          steps: [
            `Open ${q(t("nav.countReports"))}, the write-offs tab, and press ${q(t("docs.newWriteOff"))}.`,
            `Choose the site, the reason (spoilage, expired, breakage, staff use, other) and the products. Each product comes off its own place: bar products off the bar, kitchen products off the kitchen.`,
          ],
        },
      ],
    },
    {
      // shopping/ShoppingPage.tsx (shopping_fill; Items tab: manage_shopping), services/shopping.py
      id: "shopping",
      title: t("nav.shopping"),
      perm: ["shopping_fill"],
      items: [
        {
          id: "check",
          title: "Marking what to buy",
          steps: [
            `Open ${q(t("nav.shopping"))}, ${q(t("shopping.tabs.check"))}, and choose the site.`,
            `Mark every item: V = buy, X = not needed. Some items also take a variant (the letters) or how many are left.`,
          ],
          img: "shopping",
        },
        {
          id: "to-buy",
          title: "Buying",
          text: [
            `${q(t("shopping.tabs.list"))} shows what is marked V, from every site; tick what you have bought. ${q(t("shopping.earlierTitle"))} is listed too.`,
            `${q(t("shopping.tabs.week"))} shows the week: who marked what, and what was bought.`,
          ],
        },
        {
          id: "items",
          title: "The list's items",
          perm: ["manage_shopping"],
          text: [`${q(t("shopping.tabs.catalog"))}: add, rename, reorder or hide a site's items. A hidden item leaves the checklist but stays in the history.`],
        },
      ],
    },
    {
      // documents/DocumentsPage.tsx, forms.tsx, DocumentView.tsx (reverse_document); services/posting.py check_backdate (backdate)
      id: "movements",
      title: "Deliveries and transfers",
      perm: ["post_receipt", "post_transfer", "view"],
      items: [
        {
          id: "delivery",
          title: t("nav.receipts"),
          perm: ["post_receipt"],
          steps: [
            `Open ${q(t("nav.receipts"))}, press ${q(t("docs.newReceipt"))}.`,
            `Choose the site: ${t("docs.deliverToHint").toLowerCase()} Add the products and quantities; supplier and invoice number are optional.`,
            `Press ${q(t("docs.post"))}.`,
          ],
          img: "delivery",
        },
        {
          id: "transfer",
          title: t("nav.transfers"),
          perm: ["post_transfer"],
          steps: [`Open ${q(t("nav.transfers"))}, press ${q(t("docs.newTransfer"))}, choose where from and where to, add the products, press ${q(t("docs.post"))}. ${t("docs.transferSitesHint")}`],
        },
        {
          id: "date",
          title: "Entering it later",
          perm: ["post_receipt", "post_transfer"],
          text: [`${t("docs.dateHint")}`],
        },
        {
          id: "backdate",
          title: "Before a completed count",
          perm: ["backdate"],
          text: [
            `A document dated before a completed count of the same products changes what that count found. The app asks first; ${q(t("docs.postBackdated"))} posts it and marks it ${q(t("docs.backdated"))}.`,
          ],
        },
        {
          id: "backdate-staff",
          title: "Before a completed count",
          perm: ["post_receipt"],
          without: ["backdate"],
          text: ["If the app refuses a date because a count was completed after it, ask your manager."],
        },
        {
          id: "reverse",
          title: "Undoing a mistake",
          perm: ["reverse_document"],
          text: [`Open the document and press ${q(t("docs.reverse"))}. ${t("docs.reverseExplain")} Then enter it again correctly.`],
          img: "reverse",
        },
        {
          id: "journal",
          title: t("nav.journal"),
          perm: ["view"],
          text: ["Every movement of every product: who, when, which document, and the balance after it."],
        },
      ],
    },
    {
      // hours/HoursPage.tsx; services/hours.py: DAY_START 12:00, _check_day (only_today, future_day), _check_times (too_long 16 h, future_start), OVERLAP
      id: "hours",
      title: t("nav.hours"),
      perm: ["hours_own", "hours_team"],
      items: [
        {
          id: "my-hours",
          title: "Entering your shift",
          perm: ["hours_own"],
          steps: [
            `Open ${q(t("nav.hours"))} (a manager: the ${q(t("hours.mine"))} tab) and press ${q(t("hours.addShift"))} on today's row.`,
            "Choose the site, the start and the end. An end before the start is the next morning: 18:00–02:00 is 8 hours.",
            "Save. Several shifts a day are fine; two that overlap are not.",
          ],
          note: "The hours day runs from 12:00 to 12:00, so a night shift that ends in the morning is still today's until noon. A shift cannot start in the future or be longer than 16 hours.",
          img: "myHours",
        },
        {
          id: "my-hours-staff",
          title: "Fixing a past shift",
          perm: ["hours_own"],
          without: ["hours_team"],
          text: ["You can change or delete only today's shifts. For an earlier day ask your manager."],
        },
        {
          id: "team",
          title: "The team's hours",
          perm: ["hours_team"],
          text: [
            "The Team tab: everyone (but the admin) by day, with the week's total. Choose a site to see only its shifts; open a day to see and change someone's shifts.",
            "You can add, change or delete anyone's shift on any day; such a shift shows who changed it.",
          ],
          img: "team",
        },
      ],
    },
    {
      // LocationsPage.tsx (manage_sites), ProductsPage.tsx, PosItemsPage.tsx, BarMeasuresPage.tsx (manage_catalog)
      id: "catalog",
      title: t("nav.catalog"),
      perm: ["manage_catalog", "manage_sites", "view"],
      items: [
        {
          id: "find",
          title: "Finding a product",
          perm: ["view"],
          text: [`Open a site, ${q(t("nav.products"))}, and search by name, SKU or barcode.`],
        },
        {
          id: "products",
          title: "Products",
          perm: ["manage_catalog"],
          steps: [
            `Open a site, ${q(t("nav.products"))}, ${q(t("products.new"))}.`,
            `Name, SKU, category, unit (a bottle: its size in ml; a pack: its weight) and the minimum stock. ${t("products.placeHint")}`,
          ],
          note: t("products.unitsLocked"),
        },
        {
          id: "norms",
          title: `${t("nav.posItems")} and ${t("nav.barMeasures")}`,
          perm: ["manage_catalog"],
          text: [`${t("sales.posItemsExplain")} Set what one sold unit uses. A change applies to reports not written off yet; written-off reports keep their numbers.`],
        },
        {
          id: "sites",
          title: t("nav.locations"),
          perm: ["manage_sites"],
          text: ["Sites and their places: each site has one bar and one kitchen. Add a site, rename it or archive it here."],
        },
      ],
    },
    {
      // UsersPage.tsx (manage_users), SettingsPage.tsx (manage_settings); business day: services/posting.py day_start
      id: "admin",
      title: t("nav.admin"),
      perm: ["manage_users", "manage_settings"],
      items: [
        {
          id: "users",
          title: t("nav.users"),
          perm: ["manage_users"],
          steps: [
            `${q(t("users.new"))}: username, full name, a first password and the role (staff, manager, admin).`,
            `A forgotten password: open the user and set a new one.`,
            `Someone leaves: ${q(t("users.deactivate"))}. ${t("users.deactivateText")}`,
          ],
          img: "users",
        },
        {
          id: "settings",
          title: t("nav.settings"),
          perm: ["manage_settings"],
          text: [
            `${q(t("settings.timezone"))}: the bar's time zone.`,
            `${q(t("settings.businessDayStart"))}: set it once. Changing it later moves past POS days, the shopping list's morning and what counts as today: ask before changing it.`,
            `${q(t("settings.blindCount"))}: has no effect at the moment.`,
            `${q(t("settings.usageDiffPct"))}: when a line of the kitchen's evening count turns red.`,
            `${q(t("settings.backups.title"))}: OK means the backups run; Problem means they need a look. ${q(t("settings.backups.unavailable").split(":")[0])} means the backup service is not running: tell whoever runs the server.`,
          ],
          img: "settings",
        },
      ],
    },
    {
      // ErrorBoundary.tsx; Problems: the role to ask (owner, reply 532)
      id: "problems",
      title: "When something goes wrong",
      items: [
        {
          id: "error",
          title: "“Something went wrong”",
          without: ["manage_users"],
          text: ["Reload the page. If it comes back, write down what you pressed and when, and tell your manager; a manager tells the admin."],
        },
        {
          id: "error-admin",
          title: "“Something went wrong”",
          perm: ["manage_users"],
          text: [
            `Reload the page. If it comes back, check ${q(t("nav.settings"))} → ${q(t("settings.backups.title"))} and tell whoever runs the server what was pressed and when.`,
          ],
        },
        {
          id: "no-access",
          title: "A page or a button is missing",
          without: ["manage_users"],
          text: ["Your role does not include it. Ask your manager; a manager asks the admin."],
        },
      ],
    },
  ];
}

/** What a set of permissions shows: sections and items whose permissions it has any of. Empty sections go. */
export function visibleSections(sections: HelpSection[], has: (p: Permission) => boolean): HelpSection[] {
  const ok = (perm?: Permission[]) => !perm || perm.some(has);
  return sections
    .filter((s) => ok(s.perm))
    .map((s) => ({ ...s, items: s.items.filter((i) => ok(i.perm) && !(i.without ?? []).some(has)) }))
    .filter((s) => s.items.length > 0);
}
