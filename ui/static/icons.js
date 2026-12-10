// Shared 24x24 line icons (stroke = currentColor). Used for the menu, dashboard tiles, entity types and the connection map nodes.
// icon(name) returns an <svg> element; icons are decorative (aria-hidden) because a text label always sits beside them.
export const ICON = {
  person: "M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 21c0-4 3.6-6.5 8-6.5s8 2.5 8 6.5",
  house: "M3 11.5 12 4l9 7.5M5.5 10v10.5h13V10M10 20.5v-5.5h4v5.5",
  school: "M2.5 21h19M5 21V10l7-5 7 5v11M10 21v-4.5h4V21M12 5V2h3.5",
  gov: "M3 21h18M12 3 21 8.5H3zM5.5 11v7.5M10 11v7.5M14 11v7.5M18.5 11v7.5",
  doc: "M6.5 2.5h8l5 5v14h-13zM14.5 2.5v5h5M9.5 12.5h7M9.5 16.5h7",
  group: "M8 5.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM16.5 5.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM2 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5M11.5 15.2c1.3-.5 3-.7 5-.7 3.3 0 5.5 2.2 5.5 5.5",
  church: "M12 2v6M9.5 4.5h5M5 21v-9l7-4 7 4v9zM10 21v-4a2 2 0 0 1 4 0v4",
  social: "M12 8.2a3.8 3.8 0 1 0 0 7.6 3.8 3.8 0 0 0 0-7.6zM15.8 8.5v4.8a2.6 2.6 0 0 0 5.2 0V12a9 9 0 1 0-3.6 7.2",
  court: "M12 3v17.5M7.5 21h9M4.5 7h15M4.5 7 2 13a2.6 2.6 0 0 0 5 0zM19.5 7 17 13a2.6 2.6 0 0 0 5 0z",
  license: "M2.5 5h19v14h-19zM8.5 8.8a2.2 2.2 0 1 0 0 4.4 2.2 2.2 0 0 0 0-4.4zM14.5 10h4.5M14.5 14h4.5",
  fund: "M12 2.5a9.5 9.5 0 1 0 0 19 9.5 9.5 0 0 0 0-19zM15.2 9a3.2 2.2 0 0 0-3.2-1.6c-1.9 0-3.1 1-3.1 2.2 0 2.9 6.3 1.6 6.3 4.6 0 1.3-1.3 2.3-3.2 2.3a3.3 2.3 0 0 1-3.3-1.7M12 5.5v13",
  event: "M3 5h18v16H3zM3 10h18M8 2.5v4.5M16 2.5v4.5",
  building: "M5 21V4h14v17M9 8h2M13 8h2M9 12h2M13 12h2M9 16h2M13 16h2M3 21h18",

  // app sections
  dashboard: "M3.5 3.5h7v7h-7zM13.5 3.5h7v4h-7zM13.5 10.5h7v10h-7zM3.5 13.5h7v7h-7z",
  search: "M10.5 3.5a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM15.8 15.8 21 21",
  evidence: "M3 7.5V20h18V7.5M3 7.5V4h6.5l2 3.5H21M12 12v5M9.5 14.5h5",
  findings: "M4.5 3.5h15v17h-15zM8 8.5h8M8 12h8M8 15.5h4.5M15.5 16.5l1.5 1.5 3-3.2",
  documents: "M6.5 2.5h8l5 5v14h-13zM14.5 2.5v5h5M9.5 11h7M9.5 14.5h7M9.5 18h4",
  timeline: "M3 12h18M6 12V7M12 12v5M18 12V8M6 7h.01M12 17h.01M18 8h.01",
  connections: "M5.5 5.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM18.5 13.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM18.5 4a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM8 9.2l8.5 5M8 7.5l8.5-.8",
  tables: "M3 4.5h18v15H3zM3 9.5h18M3 14.5h18M9 4.5v15",
  actions: "M5 3.5h14v17H5zM9 8.5h6M9 12.5h6M9 16.5h3M7 8.5l.01 0M7 12.5l.01 0",
  boards: "M3 21h18M12 3 21 8.5H3zM5.5 11v7.5M10 11v7.5M14 11v7.5M18.5 11v7.5",
  "board-notes": "M4 4.5h16v11H8l-4 4zM8 9h8M8 12h5",
  connectors: "M9 3v5M15 3v5M6 8h12v4a6 6 0 0 1-12 0zM12 18v3",
  share: "M18 4.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM6 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM18 14.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5zM8.2 10.8l7.6-4.1M8.2 13.2l7.6 4.1",
  help: "M12 2.5a9.5 9.5 0 1 0 0 19 9.5 9.5 0 0 0 0-19zM9.3 9.3A2.8 2.8 0 0 1 12 7.5c1.6 0 2.8 1.1 2.8 2.5 0 1.9-2.8 2-2.8 4M12 17.2h.01",
  settings: "M12 8.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7zM19.4 13.5a7.6 7.6 0 0 0 0-3l2-1.5-2-3.5-2.3.9a7.7 7.7 0 0 0-2.6-1.5L14 2h-4l-.5 2.4a7.7 7.7 0 0 0-2.6 1.5l-2.3-.9-2 3.5 2 1.5a7.6 7.6 0 0 0 0 3l-2 1.5 2 3.5 2.3-.9a7.7 7.7 0 0 0 2.6 1.5L10 22h4l.5-2.4a7.7 7.7 0 0 0 2.6-1.5l2.3.9 2-3.5z",
  view: "M3 5h18v14H3zM3 9h18M7 7h.01M10 7h.01",
  entities: "M8 5.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM16.5 5.5a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM2 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5M11.5 15.2c1.3-.5 3-.7 5-.7 3.3 0 5.5 2.2 5.5 5.5",
  tag: "M3 12V3h9l9 9-9 9zM7.5 7.5h.01",
  photo: "M3 6h4l1.5-2h7L17 6h4v14H3zM12 9.5a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
  folder: "M3 6.5V19h18V8.5H11L9 6.5z",
};

const NS = "http://www.w3.org/2000/svg";
export function icon(name, size = 18) {
  const svg = document.createElementNS(NS, "svg");
  for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", width: size, height: size, fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round", class: "ico", "aria-hidden": "true", focusable: "false" })) svg.setAttribute(k, v);
  const path = document.createElementNS(NS, "path");
  path.setAttribute("d", ICON[name] || ICON.doc);
  svg.append(path);
  return svg;
}

// The icon for an entity of a given type (Person, Business, Address, Social).
export const typeIcon = (type, size) => icon({ Person: "person", Business: "building", Address: "house", Social: "social" }[type] || "doc", size);
