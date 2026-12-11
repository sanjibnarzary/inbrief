const stories = document.querySelector("#stories");
const homeFeed = document.querySelector("#home-feed");
const newsGrid = document.querySelector("#news-grid");
const template = document.querySelector("#story-template");
const cardTemplate = document.querySelector("#card-template");
const counter = document.querySelector("#story-counter");
const previousButton = document.querySelector("#previous-story");
const nextButton = document.querySelector("#next-story");

let currentIndex = 0;
let storyElements = [];
let articles = [];
const isHomePage = window.location.pathname === "/";
if (!isHomePage) {
	document.body.classList.add("article-view");
}

function publisherLabel(article) {
	if (article.publisher_name) {
		return article.publisher_name;
	}
	try {
		return new URL(article.source_url).hostname.replace(/^www\./, "");
	} catch {
		return "Original source";
	}
}

function formatDate(value) {
	if (!value) {
		return "Latest";
	}
	const normalized = value.includes("T") ? value : value.replace(" ", "T");
	const date = new Date(`${normalized}Z`);
	if (Number.isNaN(date.getTime())) {
		return value;
	}
	return new Intl.DateTimeFormat(undefined, {
		month: "short",
		day: "numeric",
		year: date.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined,
	}).format(date);
}

function storyDate(value) {
	if (!value) {
		return null;
	}
	const normalized = value.includes("T") ? value : value.replace(" ", "T");
	const date = new Date(`${normalized}Z`);
	return Number.isNaN(date.getTime()) ? null : date;
}

function groupArticlesByDate(items) {
	const years = new Map();
	[...items]
		.sort((left, right) => {
			const leftTime = storyDate(left.created_at)?.getTime() || 0;
			const rightTime = storyDate(right.created_at)?.getTime() || 0;
			return rightTime - leftTime;
		})
		.forEach((article) => {
			const date = storyDate(article.created_at);
			const year = date ? String(date.getUTCFullYear()) : "Undated";
			const month = date
				? String(date.getUTCMonth() + 1).padStart(2, "0")
				: "00";
			const day = date ? String(date.getUTCDate()).padStart(2, "0") : "00";
			if (!years.has(year)) {
				years.set(year, new Map());
			}
			if (!years.get(year).has(month)) {
				years.get(year).set(month, new Map());
			}
			if (!years.get(year).get(month).has(day)) {
				years.get(year).get(month).set(day, []);
			}
			years.get(year).get(month).get(day).push(article);
		});
	return years;
}

function homeArchive(items) {
	const fragment = document.createDocumentFragment();
	for (const [year, months] of groupArticlesByDate(items)) {
		const yearSection = document.createElement("section");
		yearSection.className = "archive-year";
		const yearTitle = document.createElement("h2");
		yearTitle.className = "archive-year-title";
		yearTitle.textContent = year;
		yearSection.append(yearTitle);

		for (const [month, days] of months) {
			const monthSection = document.createElement("section");
			monthSection.className = "archive-month";
			const sample = days.values().next().value[0];
			const monthDate = storyDate(sample.created_at);
			const monthTitle = document.createElement("h3");
			monthTitle.className = "archive-month-title";
			monthTitle.textContent = monthDate
				? new Intl.DateTimeFormat(undefined, {
					month: "long",
					year: "numeric",
					timeZone: "UTC",
				}).format(monthDate)
				: "Undated";
			monthSection.append(monthTitle);

			for (const [, dayArticles] of days) {
				const daySection = document.createElement("section");
				daySection.className = "archive-day";
				const dayHeader = document.createElement("div");
				dayHeader.className = "archive-day-header";
				const dayTitle = document.createElement("h4");
				dayTitle.className = "archive-day-title";
				const dayDate = storyDate(dayArticles[0].created_at);
				dayTitle.textContent = dayDate
					? new Intl.DateTimeFormat(undefined, {
						weekday: "long",
						month: "long",
						day: "numeric",
						timeZone: "UTC",
					}).format(dayDate)
					: "Date unavailable";
				const count = document.createElement("span");
				count.className = "archive-day-count";
				count.textContent = `${dayArticles.length} ${dayArticles.length === 1 ? "story" : "stories"}`;
				dayHeader.append(dayTitle, count);
				const grid = document.createElement("div");
				grid.className = "news-grid archive-day-grid";
				grid.append(...dayArticles.map(createNewsCard));
				daySection.append(dayHeader, grid);
				monthSection.append(daySection);
			}
			yearSection.append(monthSection);
		}
		fragment.append(yearSection);
	}
	return fragment;
}

function createStory(article) {
	const node = template.content.firstElementChild.cloneNode(true);
	const image = node.querySelector(".story-image");
	node.querySelector(".publisher").textContent = publisherLabel(article);
	node.querySelector(".story-date").textContent = formatDate(article.created_at);
	node.querySelector(".story-title").textContent = article.title;
	node.querySelector(".story-body").textContent = article.body;
	const source = node.querySelector(".original-link");
	source.href = article.source_url;
	source.setAttribute("aria-label", `Read original story at ${publisherLabel(article)}`);
	const directLink = node.querySelector(".copy-link");
	directLink.addEventListener("click", async () => {
		const url = new URL(article.direct_url, window.location.origin).href;
		try {
			await navigator.clipboard.writeText(url);
		} catch {
			const temporary = document.createElement("textarea");
			temporary.value = url;
			document.body.append(temporary);
			temporary.select();
			document.execCommand("copy");
			temporary.remove();
		}
		directLink.classList.add("is-copied");
		directLink.firstChild.textContent = "Link copied ";
		window.setTimeout(() => {
			directLink.classList.remove("is-copied");
			directLink.firstChild.textContent = "Copy direct link ";
		}, 1800);
	});
	const shareCard = node.querySelector(".share-card-link");
	shareCard.addEventListener("click", async () => {
		const imageUrl = `/api/news/${article.id}/share.png`;
		const pageUrl = new URL(article.direct_url, window.location.origin).href;
		shareCard.disabled = true;
		try {
			const response = await fetch(imageUrl);
			if (!response.ok) {
				throw new Error("Could not create the share image");
			}
			const blob = await response.blob();
			const file = new File([blob], `inbrief-${article.slug}.png`, {
				type: "image/png",
			});
			if (navigator.share && (!navigator.canShare || navigator.canShare({ files: [file] }))) {
				try {
					await navigator.share({
						title: article.title,
						text: article.title,
						url: pageUrl,
						files: [file],
					});
					return;
				} catch (error) {
					if (error.name === "AbortError") {
						return;
					}
				}
			}
			{
				const download = document.createElement("a");
				download.href = URL.createObjectURL(blob);
				download.download = file.name;
				download.click();
				URL.revokeObjectURL(download.href);
			}
		} catch (error) {
			if (error.name !== "AbortError") {
				console.error(error);
			}
		} finally {
			shareCard.disabled = false;
		}
	});

	if (article.image_url) {
		image.src = article.image_url;
		image.alt = article.original_title || article.title;
		image.loading = "lazy";
		image.decoding = "async";
		image.addEventListener("load", () => image.classList.add("is-loaded"), { once: true });
		image.addEventListener("error", () => image.classList.add("has-error"), { once: true });
	} else {
		image.remove();
	}
	return node;
}

function createNewsCard(article) {
	const card = cardTemplate.content.firstElementChild.cloneNode(true);
	const image = card.querySelector(".card-image");
	card.href = article.direct_url;
	card.querySelector(".card-publisher").textContent = publisherLabel(article);
	card.querySelector(".card-date").textContent = formatDate(article.created_at);
	card.querySelector(".card-title").textContent = article.title;
	if (article.image_url) {
		image.src = article.image_url;
		image.alt = article.original_title || article.title;
		image.loading = "lazy";
		image.decoding = "async";
		image.addEventListener("load", () => image.classList.add("is-loaded"), { once: true });
		image.addEventListener("error", () => image.classList.add("has-error"), { once: true });
	} else {
		image.remove();
	}
	return card;
}

function updateNavigation() {
	if (isHomePage) {
		return;
	}
	previousButton.disabled = currentIndex <= 0;
	nextButton.disabled = currentIndex >= storyElements.length - 1;
	counter.textContent = storyElements.length
		? `${String(currentIndex + 1).padStart(2, "0")} / ${String(storyElements.length).padStart(2, "0")}`
		: "No stories";
	const article = articles[currentIndex];
	if (article) {
		history.replaceState({ articleId: article.id }, article.title, article.direct_url);
		document.title = `${article.title} — Inbrief`;
	}
}

function scrollToStory(index) {
	const target = Math.min(Math.max(index, 0), storyElements.length - 1);
	if (storyElements[target]) {
		storyElements[target].scrollIntoView({ behavior: "smooth", block: "start" });
	}
}

async function loadStories() {
	const response = await fetch("/api/news?limit=100");
	if (!response.ok) {
		throw new Error(`News request failed with status ${response.status}`);
	}
	const payload = await response.json();
	articles = payload.articles;
	if (isHomePage) {
		document.body.classList.add("home-view");
		stories.hidden = true;
		previousButton.hidden = true;
		nextButton.hidden = true;
		document.querySelector(".keyboard-hint").hidden = true;
		counter.textContent = `${articles.length} stories`;
		newsGrid.replaceChildren(homeArchive(articles));
		return;
	}
	const requestedSlug = window.location.pathname.startsWith("/news/")
		? decodeURIComponent(window.location.pathname.slice("/news/".length))
		: null;
	stories.replaceChildren();
	let directArticle = null;
	if (requestedSlug) {
		directArticle = payload.articles.find((article) => article.slug === requestedSlug);
		if (!directArticle) {
			const directResponse = await fetch(`/api/news/slug/${encodeURIComponent(requestedSlug)}`);
			if (directResponse.ok) {
				const directPayload = await directResponse.json();
				directArticle = directPayload.article;
			}
		}
		if (directArticle) {
			articles = [
				directArticle,
				...payload.articles.filter((article) => article.id !== directArticle.id),
			];
		}
	}
	storyElements = articles.map(createStory);

	if (!storyElements.length) {
		const empty = document.createElement("section");
		empty.className = "empty-state";
		empty.innerHTML = "<strong>No stories yet</strong><p>Run the RSS news fetcher, then refresh.</p>";
		stories.append(empty);
		updateNavigation();
		return;
	}

	const fragment = document.createDocumentFragment();
	storyElements.forEach((story) => fragment.append(story));
	stories.append(fragment);

	const observer = new IntersectionObserver(
		(entries) => {
			const visible = entries
				.filter((entry) => entry.isIntersecting)
				.sort((left, right) => right.intersectionRatio - left.intersectionRatio)[0];
			if (!visible) {
				return;
			}
			const index = storyElements.indexOf(visible.target);
			currentIndex = index;
			storyElements.forEach((story, storyIndex) => {
				story.classList.toggle("is-visible", storyIndex === index);
			});
			updateNavigation();
		},
		{ root: stories, threshold: [0.55, 0.75] },
	);
	storyElements.forEach((story) => observer.observe(story));
	storyElements[0].classList.add("is-visible");
	updateNavigation();
}

previousButton.addEventListener("click", () => scrollToStory(currentIndex - 1));
nextButton.addEventListener("click", () => scrollToStory(currentIndex + 1));

window.addEventListener("keydown", (event) => {
	if (event.target.matches("a, button, input, textarea, select")) {
		return;
	}
	if (["ArrowDown", "PageDown", " "].includes(event.key)) {
		event.preventDefault();
		scrollToStory(currentIndex + 1);
	} else if (["ArrowUp", "PageUp"].includes(event.key)) {
		event.preventDefault();
		scrollToStory(currentIndex - 1);
	} else if (event.key === "Home") {
		event.preventDefault();
		scrollToStory(0);
	} else if (event.key === "End") {
		event.preventDefault();
		scrollToStory(storyElements.length - 1);
	}
});

loadStories().catch((error) => {
	console.error(error);
	const target = isHomePage ? newsGrid : stories;
	target.innerHTML = `
		<section class="empty-state">
			<strong>Could not load the news</strong>
			<p>Check that the Inbrief server can read news.db.</p>
		</section>`;
	updateNavigation();
});
