// Keep the file preview self-contained. Only fixed public build assets are cached.
import { readFileSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
const read = (p) => readFileSync("dist/" + p, "utf8");
const index = read("index.html");
const js = index.match(/src="(.+?\.js)"/)[1];
const css = index.match(/href="(.+?\.css)"/)[1];
const legal = [
  "Required Notice: Copyright 2026 AmicBeam (https://github.com/AmicBeam/latentlink-crowds)",
  readFileSync("../LICENSE", "utf8"),
  ...["react", "react-dom", "scheduler", "lucide-react"].map(
    (name) =>
      name + "\n" + readFileSync("node_modules/" + name + "/LICENSE", "utf8"),
  ),
].join("\n\n");
writeFileSync("dist/NOTICE.txt", legal);
let html = index
  .replace(/ *<link [^>]+>| *<script [^>]+><\/script>/g, "")
  .replace("</head>", () => "<style>" + read(css) + "</style></head>")
  .replace(
    "</body>",
    () =>
      '<script type="module">' +
      read(js).replace(/<\/script/gi, "<\\/script") +
      "</script></body>",
  );
for (const image of ["mark.svg", "orbit.svg"]) {
  html = html.replaceAll(
    "./" + image,
    "data:image/svg+xml;base64," + Buffer.from(read(image)).toString("base64"),
  );
}
writeFileSync(
  "dist/LatentLink.html",
  html + "\n<!--\n" + legal.replaceAll("-->", "-- >") + "\n-->",
);
const assets = [
  "./",
  "./index.html",
  js,
  css,
  "./manifest.webmanifest",
  "./icon-192.png",
  "./icon-512.png",
  "./mark.svg",
  "./orbit.svg",
  "./NOTICE.txt",
];
const hash = createHash("sha256");
for (const path of assets.slice(1)) hash.update(readFileSync("dist/" + path));
const version = hash.digest("hex").slice(0, 16);
writeFileSync(
  "dist/sw.js",
  `
const prefix='latentlink-ui:'+self.registration.scope+':'
const current=prefix+'${version}'
const files=${JSON.stringify(assets)}.map(p=>new URL(p,self.registration.scope).href)
self.addEventListener('install',event=>event.waitUntil(caches.open(current).then(c=>c.addAll(files))))
self.addEventListener('activate',event=>event.waitUntil((async()=>{
  for(const k of await caches.keys()) if(k.startsWith(prefix)&&k!==current) await caches.delete(k)
  await self.clients.claim()
})()))
self.addEventListener('fetch',event=>{
  if(event.request.method==='GET' && files.includes(event.request.url)){
    event.respondWith(caches.open(current).then(async c=>await c.match(event.request.url)||fetch(event.request)))
  }
})
`,
);
