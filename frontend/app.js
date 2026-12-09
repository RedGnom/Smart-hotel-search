(() => {
  const LIVE_EXAMPLES_POOL = [
    {
      label: "Тихий отель в Питере на выходные с завтраком",
      query: "Тихий отель в Питере на выходные для двоих с завтраком до 6000 рублей",
    },
    {
      label: "Недорогие апартаменты в Перми на 3 дня",
      query: "Недорогие апартаменты в Перми на 3 дня с кухней",
    },
    {
      label: "Сочи: отель с бассейном и видом на море",
      query: "Отель в Сочи с бассейном и видом на море на двоих",
    },
    {
      label: "Казань рядом с Кремлём и завтраком",
      query: "Уютный отель в Казани рядом с Кремлём и вкусным завтраком",
    },
    {
      label: "Москва: светлые апартаменты недалеко от метро",
      query: "Апартаменты в Москве с кухней рядом с метро до 5000 рублей",
    },
    {
      label: "Екатеринбург: отель со СПА-зоной в центре",
      query: "Отель в центре Екатеринбурга со СПА и парковкой на 2 ночи",
    },
    {
      label: "Калининград с красивым видом на собор",
      query: "Спокойный отель в Калининграде с завтраком и видом на город",
    },
    {
      label: "Нижний Новгород с видом на Волгу",
      query: "Отель в Нижнем Новгороде с видом на Волгу и парковкой на выходные",
    },
    {
      label: "В Питер с собакой на 4 дня",
      query: "Семейные апартаменты в Санкт-Петербурге с кухней, можно с животными, на 4 дня",
    },
    {
      label: "Подешевле в Казани у пешеходной улицы",
      query: "Отель в Казани подешевле рядом с метро и центром",
    },
    {
      label: "Командировка в Москву завтра на 2 ночи",
      query: "Отель в Москве завтра на 2 ночи с быстрым Wi-Fi и завтраком",
    },
    {
      label: "Адлер недорого для семьи с парковкой",
      query: "Недорогой отель в Адлере с бассейном, тихой улицей и парковкой для троих",
    },
    {
      label: "Пермь: отель с видом на Каму",
      query: "Отель в центре Перми с видом на Каму и завтраком до 5500 рублей",
    },
    {
      label: "Апартаменты в Калининграде в тихом районе",
      query: "Тихие апартаменты в Калининграде с кухней и парковкой для семьи",
    },
    {
      label: "Бюджетно в Екатеринбурге у Плотинки",
      query: "Апартаменты в Екатеринбурге недорого с кухней у метро",
    },
    {
      label: "Романтические выходные в центре Москвы",
      query: "Бутик-отель в центре Москвы на выходные для двоих с завтраком",
    },
  ];

  const EXAMPLES_VISIBLE_COUNT = 4;
  let exampleOffset = 0;
  let examplesPaused = false;
  let isAnimatingExamples = false;
  let lastParsedParams = null;

  const el = {
    searchForm: document.getElementById("search-form"),
    searchInput: document.getElementById("search-input"),
    searchSubmit: document.getElementById("search-submit"),
    examplesBar: document.getElementById("examples-bar"),
    examplesList: document.getElementById("examples-list"),
    turboToggle: document.getElementById("turbo-toggle"),
    btnShuffleExamples: document.getElementById("btn-shuffle-examples"),
    statusArea: document.getElementById("status-area"),
    parsedSection: document.getElementById("parsed-section"),
    parsedPills: document.getElementById("parsed-pills"),
    llmModeBadge: document.getElementById("llm-mode-badge"),
    resultsSection: document.getElementById("results-section"),
    resultsTitle: document.getElementById("results-title"),
    resultsCount: document.getElementById("results-count"),
    hotelsGrid: document.getElementById("hotels-grid"),
    btnHistory: document.getElementById("btn-history"),
    historyDrawer: document.getElementById("history-drawer"),
    historyBackdrop: document.getElementById("history-backdrop"),
    btnHistoryClose: document.getElementById("btn-history-close"),
    historyList: document.getElementById("history-list"),
    hotelModal: document.getElementById("hotel-modal"),
    hotelModalBackdrop: document.getElementById("hotel-modal-backdrop"),
    btnHotelModalClose: document.getElementById("btn-hotel-modal-close"),
    hotelModalTitle: document.getElementById("hotel-modal-title"),
    hotelModalBody: document.getElementById("hotel-modal-body"),
  };

  function showStatus(message, isError = false) {
    el.statusArea.textContent = message;
    el.statusArea.classList.toggle("error", isError);
    el.statusArea.classList.remove("hidden");
  }

  function hideStatus() {
    el.statusArea.classList.add("hidden");
    el.statusArea.textContent = "";
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function createEl(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function formatPrice(value) {
    return new Intl.NumberFormat("ru-RU").format(value) + " ₽ / ночь";
  }

  function renderParsedParams(params, llmMode) {
    clearChildren(el.parsedPills);
    el.llmModeBadge.textContent =
      llmMode === "external_llm" ? "Gemini LLM API" : "Локальный NLP-парсер";

    const pills = [];
    if (params.city) {
      const cityLabel = params.city_corrected_from
        ? `Город: ${params.city} (исправлено из «${params.city_corrected_from}»)`
        : `Город: ${params.city}`;
      pills.push(cityLabel);
    }
    if (params.check_in && params.check_out) {
      pills.push(`Даты: ${params.check_in} — ${params.check_out}`);
    }
    pills.push(`Гостей: ${params.guests}`);
    if (params.budget_max) {
      pills.push(`Бюджет: до ${params.budget_max} ₽`);
    } else if (params.budget_mode === "budget") {
      pills.push("Бюджет: недорогие варианты");
    } else if (params.budget_mode === "luxury") {
      pills.push("Бюджет: повышенный класс");
    }
    if (params.property_type === "hotel") pills.push("Тип: отель");
    if (params.property_type === "apartment") pills.push("Тип: апартаменты");
    if (Array.isArray(params.wishes) && params.wishes.length > 0) {
      pills.push(`Пожелания: ${params.wishes.join(", ")}`);
    }

    pills.forEach((text) => {
      el.parsedPills.appendChild(createEl("span", "pill", text));
    });
    el.parsedSection.classList.remove("hidden");
  }

  function buildSummaryBox(title, items, kind) {
    const box = createEl("div", `summary-box ${kind}`);
    box.appendChild(createEl("h4", "", title));
    const list = document.createElement("ul");
    items.forEach((item) => {
      list.appendChild(createEl("li", "", item));
    });
    box.appendChild(list);
    return box;
  }

  function formatRating(hotel) {
    return hotel.rating_scale === 10
      ? `★ ${hotel.rating.toFixed(1)}/10`
      : `★ ${hotel.rating.toFixed(1)}`;
  }

  function fillSummaryContainer(container, summary, reviewsCount) {
    clearChildren(container);
    if (summary) {
      const summaryGrid = createEl("div", "summary-grid");
      if (summary.pros && summary.pros.length > 0) {
        summaryGrid.appendChild(buildSummaryBox("Плюсы по отзывам", summary.pros, "pros"));
      }
      if (summary.cons && summary.cons.length > 0) {
        summaryGrid.appendChild(buildSummaryBox("Минусы по отзывам", summary.cons, "cons"));
      }
      container.appendChild(summaryGrid);
    } else if (reviewsCount > 0) {
      container.appendChild(
        createEl("div", "no-reviews-note", `Загружаем и анализируем ${reviewsCount} отзывов гостей...`)
      );
    } else {
      container.appendChild(
        createEl("div", "no-reviews-note", "У этого объекта пока нет отзывов гостей.")
      );
    }
  }

  function renderHotels(hotels, city) {
    clearChildren(el.hotelsGrid);
    el.resultsTitle.textContent = city
      ? `Подборка в г. ${city}`
      : "Подходящие варианты";
    el.resultsCount.textContent = `Найдено: ${hotels.length}`;

    if (hotels.length === 0) {
      el.hotelsGrid.appendChild(
        createEl("p", "", "По заданным критериям подходящих объектов не найдено.")
      );
      el.resultsSection.classList.remove("hidden");
      return;
    }

    hotels.forEach((hotel) => {
      const card = createEl("article", "hotel-card");
      card.dataset.hotelId = hotel.id;

      const media = createEl("div", "hotel-media");
      const img = document.createElement("img");
      img.src = hotel.image_url;
      img.alt = hotel.name;
      img.loading = "lazy";
      media.appendChild(img);

      const typeLabel = hotel.property_type === "apartment" ? "Апартаменты" : "Отель";
      media.appendChild(createEl("span", "type-badge", typeLabel));
      media.appendChild(createEl("span", "match-badge", `${hotel.match_score}% совпадение`));
      card.appendChild(media);

      const body = createEl("div", "hotel-body");

      const top = createEl("div", "hotel-top");
      top.appendChild(createEl("h3", "hotel-title", hotel.name));
      top.appendChild(createEl("span", "hotel-rating", formatRating(hotel)));
      body.appendChild(top);

      body.appendChild(createEl("p", "hotel-address", `${hotel.city}, ${hotel.address}`));
      body.appendChild(createEl("p", "hotel-desc", hotel.description));

      const summarySlot = createEl("div", "card-summary-slot");
      fillSummaryContainer(summarySlot, hotel.review_summary, hotel.reviews_count);
      body.appendChild(summarySlot);

      const footer = createEl("div", "hotel-footer");
      const priceBox = createEl("div", "hotel-price");
      priceBox.appendChild(createEl("strong", "", formatPrice(hotel.price_per_night)));
      priceBox.appendChild(createEl("small", "", `Свободно номеров: ${hotel.available_rooms}`));
      footer.appendChild(priceBox);

      const detailBtn = createEl("button", "btn btn-primary", "Подробнее");
      detailBtn.type = "button";
      detailBtn.addEventListener("click", () => openHotelDetail(hotel));
      footer.appendChild(detailBtn);

      body.appendChild(footer);
      card.appendChild(body);
      el.hotelsGrid.appendChild(card);
    });

    el.resultsSection.classList.remove("hidden");
  }

  async function enrichSummariesAsync(hotels) {
    const pendingIds = hotels
      .filter((h) => h.reviews_count > 0 && (!h.review_summary || h.review_summary.source !== "llm"))
      .map((h) => h.id);
    if (pendingIds.length === 0) return;

    try {
      const resp = await fetch("/api/hotels/summarize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ hotel_ids: pendingIds }),
      });
      if (!resp.ok) return;
      const summaryMap = await resp.json();
      hotels.forEach((hotel) => {
        const updated = summaryMap[hotel.id];
        if (!updated) return;
        hotel.review_summary = updated;
        const card = el.hotelsGrid.querySelector(`[data-hotel-id="${hotel.id}"]`);
        const slot = card ? card.querySelector(".card-summary-slot") : null;
        if (slot) {
          fillSummaryContainer(slot, updated, hotel.reviews_count);
        }
      });
    } catch (_err) {
      // Оставляем быстрый локальный экспресс-анализ без ошибки для пользователя
    }
  }

  function calcNightsCount() {
    if (!lastParsedParams || !lastParsedParams.check_in || !lastParsedParams.check_out) {
      return null;
    }
    const start = new Date(lastParsedParams.check_in);
    const end = new Date(lastParsedParams.check_out);
    const diff = Math.round((end - start) / (1000 * 60 * 60 * 24));
    return diff > 0 ? diff : null;
  }

  function closeHotelModal() {
    el.hotelModal.classList.add("hidden");
  }

  function buildDetailGallery(detail) {
    const photos = Array.isArray(detail.gallery_urls) && detail.gallery_urls.length > 0
      ? detail.gallery_urls
      : [detail.image_url];
    let activeIdx = 0;

    const gallery = createEl("div", "detail-gallery");
    const hero = createEl("div", "detail-hero");
    const img = document.createElement("img");
    img.src = photos[0];
    img.alt = detail.name;
    hero.appendChild(img);

    const typeLabel = detail.property_type === "apartment" ? "Апартаменты" : "Отель";
    hero.appendChild(createEl("span", "type-badge", typeLabel));
    hero.appendChild(createEl("span", "match-badge", `${detail.match_score}% совпадение`));

    const counter = createEl("span", "gallery-counter", `1 / ${photos.length}`);
    hero.appendChild(counter);

    const thumbButtons = [];
    function selectPhoto(nextIdx) {
      activeIdx = (nextIdx + photos.length) % photos.length;
      img.style.opacity = "0.55";
      img.src = photos[activeIdx];
      img.onload = () => {
        img.style.opacity = "1";
      };
      counter.textContent = `${activeIdx + 1} / ${photos.length}`;
      thumbButtons.forEach((btn, idx) => btn.classList.toggle("active", idx === activeIdx));
    }

    if (photos.length > 1) {
      const prevBtn = createEl("button", "gallery-nav prev", "‹");
      prevBtn.type = "button";
      prevBtn.setAttribute("aria-label", "Предыдущее фото");
      prevBtn.addEventListener("click", () => selectPhoto(activeIdx - 1));

      const nextBtn = createEl("button", "gallery-nav next", "›");
      nextBtn.type = "button";
      nextBtn.setAttribute("aria-label", "Следующее фото");
      nextBtn.addEventListener("click", () => selectPhoto(activeIdx + 1));

      hero.appendChild(prevBtn);
      hero.appendChild(nextBtn);
    }

    gallery.appendChild(hero);

    if (photos.length > 1) {
      const thumbs = createEl("div", "detail-thumbs");
      photos.forEach((src, idx) => {
        const tBtn = createEl("button", idx === 0 ? "detail-thumb-btn active" : "detail-thumb-btn");
        tBtn.type = "button";
        tBtn.setAttribute("aria-label", `Фото ${idx + 1}`);
        const tImg = document.createElement("img");
        tImg.src = src;
        tImg.alt = `${detail.name} — фото ${idx + 1}`;
        tImg.loading = "lazy";
        tBtn.appendChild(tImg);
        tBtn.addEventListener("click", () => selectPhoto(idx));
        thumbButtons.push(tBtn);
        thumbs.appendChild(tBtn);
      });
      gallery.appendChild(thumbs);
    }

    return gallery;
  }

  async function openHotelDetail(previewHotel) {
    el.hotelModalTitle.textContent = previewHotel.name;
    clearChildren(el.hotelModalBody);
    el.hotelModalBody.appendChild(createEl("p", "", "Загружаем подробную карточку и фотографии..."));
    el.hotelModal.classList.remove("hidden");

    try {
      const resp = await fetch(
        `/api/hotels/${encodeURIComponent(previewHotel.id)}?match_score=${encodeURIComponent(previewHotel.match_score)}`
      );
      if (!resp.ok) {
        clearChildren(el.hotelModalBody);
        el.hotelModalBody.appendChild(createEl("p", "", "Не удалось загрузить подробную карточку."));
        return;
      }

      const detail = await resp.json();
      clearChildren(el.hotelModalBody);

      el.hotelModalBody.appendChild(buildDetailGallery(detail));

      const topRow = createEl("div", "detail-top-row");
      topRow.appendChild(createEl("p", "hotel-address", `${detail.city}, ${detail.address}`));
      topRow.appendChild(createEl("span", "hotel-rating", `${formatRating(detail)} · Отзывов: ${detail.reviews_count}`));
      el.hotelModalBody.appendChild(topRow);

      const priceBox = createEl("div", "detail-price-box");
      const leftPrice = document.createElement("div");
      leftPrice.appendChild(createEl("div", "detail-price-main", formatPrice(detail.price_per_night)));
      const nights = calcNightsCount();
      if (nights) {
        const total = new Intl.NumberFormat("ru-RU").format(detail.price_per_night * nights);
        leftPrice.appendChild(createEl("small", "", `За ${nights} ноч.: ${total} ₽ (${lastParsedParams.check_in} — ${lastParsedParams.check_out})`));
      }
      priceBox.appendChild(leftPrice);
      priceBox.appendChild(createEl("span", "pill", `Свободно номеров: ${detail.available_rooms}`));
      el.hotelModalBody.appendChild(priceBox);

      const metaGrid = createEl("div", "detail-meta-grid");
      const mGuests = createEl("div", "detail-meta-item");
      mGuests.appendChild(createEl("small", "", "Вместимость"));
      mGuests.appendChild(document.createTextNode(`До ${detail.max_guests} гостей`));
      metaGrid.appendChild(mGuests);

      const mCheck = createEl("div", "detail-meta-item");
      mCheck.appendChild(createEl("small", "", "Заезд / выезд"));
      mCheck.appendChild(document.createTextNode(`С ${detail.check_in_time} · До ${detail.check_out_time}`));
      metaGrid.appendChild(mCheck);

      if (Array.isArray(previewHotel.match_reasons) && previewHotel.match_reasons.length > 0) {
        const mReason = createEl("div", "detail-meta-item");
        mReason.appendChild(createEl("small", "", "Почему подходит"));
        mReason.appendChild(document.createTextNode(previewHotel.match_reasons.join(" · ")));
        metaGrid.appendChild(mReason);
      }
      el.hotelModalBody.appendChild(metaGrid);

      el.hotelModalBody.appendChild(createEl("p", "hotel-desc", detail.description));

      if (Array.isArray(detail.amenities) && detail.amenities.length > 0) {
        const amenWrap = document.createElement("div");
        amenWrap.appendChild(createEl("h3", "detail-section-title", "Удобства и особенности"));
        const tags = createEl("div", "detail-tags");
        detail.amenities.forEach((a) => tags.appendChild(createEl("span", "detail-tag", a)));
        amenWrap.appendChild(tags);
        el.hotelModalBody.appendChild(amenWrap);
      }

      if (detail.aspect_scores && Object.keys(detail.aspect_scores).length > 0) {
        const aspWrap = document.createElement("div");
        aspWrap.appendChild(createEl("h3", "detail-section-title", "Реальные оценки гостей по аспектам"));
        const aspGrid = createEl("div", "aspect-grid");
        Object.entries(detail.aspect_scores).forEach(([k, v]) => {
          const pill = createEl("div", "aspect-pill");
          pill.appendChild(createEl("span", "", k));
          pill.appendChild(createEl("strong", "", Number(v).toFixed(1)));
          aspGrid.appendChild(pill);
        });
        aspWrap.appendChild(aspGrid);
        el.hotelModalBody.appendChild(aspWrap);
      }

      if (detail.review_summary) {
        const sumWrap = document.createElement("div");
        sumWrap.appendChild(createEl("h3", "detail-section-title", "Анализ отзывов гостей"));
        const summaryGrid = createEl("div", "detail-summary-grid");
        if (detail.review_summary.pros && detail.review_summary.pros.length > 0) {
          summaryGrid.appendChild(buildSummaryBox("Главные плюсы", detail.review_summary.pros, "pros"));
        }
        if (detail.review_summary.cons && detail.review_summary.cons.length > 0) {
          summaryGrid.appendChild(buildSummaryBox("На что обратить внимание", detail.review_summary.cons, "cons"));
        }
        sumWrap.appendChild(summaryGrid);
        el.hotelModalBody.appendChild(sumWrap);
      } else {
        el.hotelModalBody.appendChild(
          createEl("div", "no-reviews-note", "У этого объекта пока нет отзывов гостей.")
        );
      }

      if (Array.isArray(detail.reviews) && detail.reviews.length > 0) {
        const revWrap = document.createElement("div");
        revWrap.appendChild(createEl("h3", "detail-section-title", "Отзывы постояльцев"));
        const revList = createEl("div", "detail-reviews-list");
        detail.reviews.forEach((text) => {
          revList.appendChild(createEl("div", "detail-review-item", text));
        });
        revWrap.appendChild(revList);
        el.hotelModalBody.appendChild(revWrap);
      }

      const modalFooter = createEl("div", "detail-footer");
      if (detail.booking_url && detail.booking_url.startsWith("https://101hotels.com/main/")) {
        const srcLink = createEl("a", "btn btn-ghost", "Открыть оригинал на 101hotels.com");
        srcLink.href = detail.booking_url;
        srcLink.target = "_blank";
        srcLink.rel = "noopener noreferrer";
        modalFooter.appendChild(srcLink);
      } else {
        modalFooter.appendChild(createEl("span", "", ""));
      }
      const closeBtn = createEl("button", "btn btn-secondary", "Закрыть");
      closeBtn.type = "button";
      closeBtn.addEventListener("click", closeHotelModal);
      modalFooter.appendChild(closeBtn);
      el.hotelModalBody.appendChild(modalFooter);
    } catch (_err) {
      clearChildren(el.hotelModalBody);
      el.hotelModalBody.appendChild(createEl("p", "", "Ошибка загрузки карточки объекта."));
    }
  }

  async function runSearch(queryText) {
    const trimmed = queryText.trim();
    if (!trimmed) return;

    hideStatus();
    el.searchSubmit.disabled = true;
    el.searchSubmit.textContent = "Подбираем...";

    try {
      const fastNlu = el.turboToggle ? Boolean(el.turboToggle.checked) : true;
      const resp = await fetch("/api/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: trimmed, defer_llm_reviews: true, fast_nlu: fastNlu }),
      });

      const data = await resp.json();
      if (!resp.ok) {
        showStatus(data.detail || "Не удалось выполнить поиск. Попробуйте позже.", true);
        return;
      }

      if (data.needs_clarification) {
        el.parsedSection.classList.add("hidden");
        el.resultsSection.classList.add("hidden");
        showStatus(data.clarification_message || "Пожалуйста, подскажите, в каком городе вы ищете отель?");
        el.searchInput.focus();
        return;
      }

      lastParsedParams = data.parsed_params;
      renderParsedParams(data.parsed_params, data.llm_mode);
      renderHotels(data.hotels, data.parsed_params.city);

      enrichSummariesAsync(data.hotels);
    } catch (_err) {
      showStatus("Ошибка соединения с сервером. Проверьте подключение.", true);
    } finally {
      el.searchSubmit.disabled = false;
      el.searchSubmit.textContent = "Подобрать";
    }
  }

  async function openHistory() {
    el.historyDrawer.classList.remove("hidden");
    clearChildren(el.historyList);
    el.historyList.appendChild(createEl("p", "", "Загрузка истории..."));

    try {
      const resp = await fetch("/api/history");
      const items = await resp.json();
      clearChildren(el.historyList);

      if (!Array.isArray(items) || items.length === 0) {
        el.historyList.appendChild(createEl("p", "", "История запросов пока пуста."));
        return;
      }

      items.forEach((item) => {
        const box = createEl("div", "history-item");
        box.appendChild(createEl("div", "history-query", item.query_sanitized));

        const cityText = item.parsed_params?.city ? `Город: ${item.parsed_params.city} · ` : "";
        const dateText = new Date(item.created_at).toLocaleString("ru-RU");
        box.appendChild(
          createEl("div", "history-meta", `${cityText}Вариантов: ${item.results_count} · ${dateText}`)
        );

        const actions = createEl("div", "history-actions");
        const repeatBtn = createEl("button", "btn btn-secondary", "Повторить");
        repeatBtn.type = "button";
        repeatBtn.addEventListener("click", () => {
          el.historyDrawer.classList.add("hidden");
          el.searchInput.value = item.query_sanitized;
          runSearch(item.query_sanitized);
        });

        const deleteBtn = createEl("button", "btn btn-ghost", "Удалить");
        deleteBtn.type = "button";
        deleteBtn.addEventListener("click", async () => {
          await fetch(`/api/history/${item.id}`, { method: "DELETE" });
          openHistory();
        });

        actions.appendChild(repeatBtn);
        actions.appendChild(deleteBtn);
        box.appendChild(actions);
        el.historyList.appendChild(box);
      });
    } catch (_err) {
      clearChildren(el.historyList);
      el.historyList.appendChild(createEl("p", "", "Ошибка загрузки истории."));
    }
  }

  function renderExampleBatch(animateIn = true) {
    clearChildren(el.examplesList);
    for (let i = 0; i < EXAMPLES_VISIBLE_COUNT; i += 1) {
      const item = LIVE_EXAMPLES_POOL[(exampleOffset + i) % LIVE_EXAMPLES_POOL.length];
      const chip = createEl("button", animateIn ? "chip-btn chip-enter" : "chip-btn", item.label);
      chip.type = "button";
      chip.title = item.query;
      if (animateIn) {
        chip.style.animationDelay = `${i * 65}ms`;
      }
      chip.addEventListener("click", () => {
        el.searchInput.value = item.query;
        el.searchInput.classList.remove("input-flash");
        void el.searchInput.offsetWidth;
        el.searchInput.classList.add("input-flash");
        runSearch(item.query);
      });
      el.examplesList.appendChild(chip);
    }
  }

  function rotateExamples() {
    if (isAnimatingExamples || !el.examplesList) return;
    isAnimatingExamples = true;

    const existing = Array.from(el.examplesList.children);
    existing.forEach((chip, idx) => {
      chip.classList.remove("chip-enter");
      chip.style.animationDelay = `${idx * 40}ms`;
      chip.classList.add("chip-exit");
    });

    window.setTimeout(() => {
      exampleOffset = (exampleOffset + EXAMPLES_VISIBLE_COUNT) % LIVE_EXAMPLES_POOL.length;
      renderExampleBatch(true);
      isAnimatingExamples = false;
    }, 280);
  }

  el.searchForm.addEventListener("submit", (e) => {
    e.preventDefault();
    runSearch(el.searchInput.value);
  });

  if (el.examplesBar) {
    el.examplesBar.addEventListener("mouseenter", () => {
      examplesPaused = true;
    });
    el.examplesBar.addEventListener("mouseleave", () => {
      examplesPaused = false;
    });
    el.examplesBar.addEventListener("focusin", () => {
      examplesPaused = true;
    });
    el.examplesBar.addEventListener("focusout", () => {
      examplesPaused = false;
    });
  }

  if (el.btnShuffleExamples) {
    el.btnShuffleExamples.addEventListener("click", () => {
      el.btnShuffleExamples.classList.add("spinning");
      rotateExamples();
      window.setTimeout(() => el.btnShuffleExamples.classList.remove("spinning"), 220);
    });
  }

  renderExampleBatch(true);
  window.setInterval(() => {
    if (!examplesPaused && !document.hidden) {
      rotateExamples();
    }
  }, 5500);

  el.btnHistory.addEventListener("click", openHistory);
  el.btnHistoryClose.addEventListener("click", () => el.historyDrawer.classList.add("hidden"));
  el.historyBackdrop.addEventListener("click", () => el.historyDrawer.classList.add("hidden"));

  el.btnHotelModalClose.addEventListener("click", closeHotelModal);
  el.hotelModalBackdrop.addEventListener("click", closeHotelModal);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      closeHotelModal();
      el.historyDrawer.classList.add("hidden");
    }
  });
})();
