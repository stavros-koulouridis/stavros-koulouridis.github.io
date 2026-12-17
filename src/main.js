// Research index: keyboard-operable tabs with a no-JavaScript reading view.
const topicTabs = [...document.querySelectorAll("[data-topic]")];
const topicPanels = [...document.querySelectorAll("[data-topic-panel]")];

function activateTopic(topic, moveFocus = false) {
  topicTabs.forEach((tab) => {
    const selected = tab.dataset.topic === topic;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && moveFocus) tab.focus();
  });
  topicPanels.forEach((panel) => {
    panel.hidden = panel.dataset.topicPanel !== topic;
  });
}

if (topicTabs.length && topicPanels.length) {
  activateTopic(topicTabs[0].dataset.topic);
  topicTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activateTopic(tab.dataset.topic));
    tab.addEventListener("keydown", (event) => {
      let nextIndex;
      if (event.key === "ArrowDown" || event.key === "ArrowRight") nextIndex = (index + 1) % topicTabs.length;
      if (event.key === "ArrowUp" || event.key === "ArrowLeft") nextIndex = (index - 1 + topicTabs.length) % topicTabs.length;
      if (event.key === "Home") nextIndex = 0;
      if (event.key === "End") nextIndex = topicTabs.length - 1;
      if (nextIndex === undefined) return;
      event.preventDefault();
      activateTopic(topicTabs[nextIndex].dataset.topic, true);
    });
  });
}

// Selected publications use the same accessible tab pattern.
const publicationTabs = [...document.querySelectorAll("[data-publication-tab]")];
const publicationPanels = [...document.querySelectorAll("[data-publication-panel]")];

function activatePublicationList(listName, moveFocus = false) {
  publicationTabs.forEach((tab) => {
    const selected = tab.dataset.publicationTab === listName;
    tab.setAttribute("aria-selected", String(selected));
    tab.tabIndex = selected ? 0 : -1;
    if (selected && moveFocus) tab.focus();
  });
  publicationPanels.forEach((panel) => {
    panel.hidden = panel.dataset.publicationPanel !== listName;
  });
}

if (publicationTabs.length && publicationPanels.length) {
  activatePublicationList(publicationTabs[0].dataset.publicationTab);
  publicationTabs.forEach((tab, index) => {
    tab.addEventListener("click", () => activatePublicationList(tab.dataset.publicationTab));
    tab.addEventListener("keydown", (event) => {
      let nextIndex;
      if (event.key === "ArrowRight") nextIndex = (index + 1) % publicationTabs.length;
      if (event.key === "ArrowLeft") nextIndex = (index - 1 + publicationTabs.length) % publicationTabs.length;
      if (event.key === "Home") nextIndex = 0;
      if (event.key === "End") nextIndex = publicationTabs.length - 1;
      if (nextIndex === undefined) return;
      event.preventDefault();
      activatePublicationList(publicationTabs[nextIndex].dataset.publicationTab, true);
    });
  });
}

// Keep the mobile menu unobtrusive after an in-page navigation.
const mobileNavigation = document.querySelector(".mobile-nav");
mobileNavigation?.querySelectorAll("a").forEach((link) => {
  link.addEventListener("click", () => { mobileNavigation.open = false; });
});

// Build refreshed content with DOM nodes so external metadata is never injected as HTML.
function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function externalLink(url, text, className = "") {
  const link = element("a", className, text + " ");
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  const marker = element("span", "", "↗");
  marker.setAttribute("aria-hidden", "true");
  link.append(marker);
  return link;
}

function displayDate(dateString, yearOnly = false) {
  if (!dateString) return "";
  const date = new Date(`${dateString}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return dateString;
  const options = yearOnly
    ? { year: "numeric", timeZone: "UTC" }
    : { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" };
  return new Intl.DateTimeFormat("en", options).format(date);
}

function publicationNode(work, yearOnly) {
  const item = element("li", "publication-item");
  const meta = element("p", "publication-meta", `${work.year || "Undated"} · ${work.venue || "Publication"}`);
  const heading = element("h4");
  heading.append(externalLink(work.url, work.title));
  const source = element("p", "publication-source");
  source.append(element("span", "", displayDate(work.date, yearOnly)));
  if (work.citedBy) {
    const citationLabel = work.citedBy === 1 ? "OpenAlex citation" : "OpenAlex citations";
    source.append(element("span", "", `${work.citedBy} ${citationLabel}`));
  }
  item.append(meta, heading, source);
  return item;
}

function renderPublicationList(listName, works) {
  const list = document.querySelector(`[data-publication-list="${listName}"]`);
  if (!list || !Array.isArray(works) || !works.length) return;
  const validWorks = works.filter((work) => work && work.title && work.url);
  if (!validWorks.length) return;
  list.replaceChildren(...validWorks.map((work) => publicationNode(work, listName === "mostCited")));
}

function renderCollaborators(collaborators) {
  if (!Array.isArray(collaborators)) return;
  collaborators.forEach((collaborator) => {
    const record = document.querySelector(`[data-collaborator-id="${collaborator.id}"]`);
    if (!record || !collaborator.entity || !Number.isFinite(collaborator.sharedCount)) return;
    if (!Array.isArray(collaborator.sharedWorks) || !collaborator.sharedWorks.length) return;
    if (!collaborator.sharedWorks.every((work) => work && work.title && work.url)) return;

    const count = record.querySelector(".person-count");
    if (count) count.textContent = `${collaborator.sharedCount} shared works`;
    const list = record.querySelector(".person ul");
    if (!list) return;
    list.replaceChildren(...collaborator.sharedWorks.map((work) => {
      const item = element("li");
      item.append(externalLink(work.url, work.title));
      return item;
    }));
  });
}

async function refreshScholarlyData() {
  try {
    const response = await fetch("./data/publications.json", { cache: "no-cache" });
    if (!response.ok) return;
    const data = await response.json();
    if (data.source !== "OpenAlex") return;

    renderPublicationList("recent", data.recent);
    renderPublicationList("mostCited", data.mostCited);
    renderCollaborators(data.collaborators);

    if (data.retrievedAt) {
      const retrieved = new Date(data.retrievedAt);
      if (!Number.isNaN(retrieved.getTime())) {
        document.querySelectorAll("[data-retrieved-at]").forEach((time) => {
          time.dateTime = data.retrievedAt.slice(0, 10);
          time.textContent = new Intl.DateTimeFormat("en", {
            day: "numeric", month: "long", year: "numeric", timeZone: "UTC",
          }).format(retrieved);
        });
      }
    }
    if (Number.isFinite(data.indexedWorks)) {
      document.querySelectorAll("[data-indexed-works]").forEach((node) => {
        node.textContent = String(data.indexedWorks);
      });
    }
  } catch {
    // The committed static markup remains available offline or after a failed fetch.
  }
}

refreshScholarlyData();
