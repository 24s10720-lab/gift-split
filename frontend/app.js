const state = {
  friends: [],
  pools: [],
  currentPool: null,
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function won(num) {
  return `${Number(num || 0).toLocaleString("ko-KR")}원`;
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(showToast._timer);
  showToast._timer = setTimeout(() => el.classList.add("hidden"), 2600);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.detail || "요청 처리 중 오류가 발생했습니다.");
  }
  return data;
}

function copyText(text, msg = "클립보드에 복사되었습니다.") {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(() => showToast(msg)).catch(() => fallbackCopy(text, msg));
  } else {
    fallbackCopy(text, msg);
  }
}

function fallbackCopy(text, msg) {
  const ta = document.createElement("textarea");
  ta.value = text;
  document.body.appendChild(ta);
  ta.select();
  document.execCommand("copy");
  document.body.removeChild(ta);
  showToast(msg);
}

// ---------- Routing ----------

function navigate(path) {
  history.pushState({}, "", path);
  renderRoute();
}

window.addEventListener("popstate", renderRoute);

async function renderRoute() {
  const path = window.location.pathname;
  const dashEl = document.getElementById("view-dashboard");
  const poolEl = document.getElementById("view-pool");

  if (path.startsWith("/pool/")) {
    const slug = path.replace("/pool/", "").replace(/\/$/, "");
    dashEl.classList.add("hidden");
    poolEl.classList.remove("hidden");
    await loadPoolDetail(slug);
  } else {
    poolEl.classList.add("hidden");
    dashEl.classList.remove("hidden");
    await loadDashboard();
  }
}

// ---------- Dashboard ----------

async function loadDashboard() {
  try {
    const [fData, pData] = await Promise.all([api("/api/friends"), api("/api/pools")]);
    state.friends = fData.friends || [];
    state.pools = pData.pools || [];
    renderBirthdayAlert();
    renderPoolsList();
    renderFriendsList();
  } catch (err) {
    showToast(err.message);
  }
}

function renderBirthdayAlert() {
  const banner = document.getElementById("birthday-alert-banner");
  const openRecipients = new Set(state.pools.filter((p) => p.status === "open").map((p) => p.recipient_name));
  const upcoming = state.friends.filter((f) => f.days_until <= 21 && !openRecipients.has(f.name));

  if (upcoming.length === 0) {
    banner.classList.add("hidden");
    return;
  }

  const next = upcoming[0];
  const dStr = next.days_until === 0 ? "오늘" : `D-${next.days_until}`;
  banner.innerHTML = `
    <div>
      <strong>🎂 다가오는 생일 알림!</strong>
      <span><strong>${escapeHtml(next.name)}</strong>님 생일(${next.birth_month}/${next.birth_day}, <strong>${dStr}</strong>)이 다가옵니다. 아직 선물방이 없어요.</span>
    </div>
    <button class="btn btn-primary btn-sm" id="btn-quick-open-pool">지금 선물방 열기</button>
  `;
  banner.classList.remove("hidden");
  document.getElementById("btn-quick-open-pool").onclick = () => openPoolModalForFriend(next);
}

function renderPoolsList() {
  const list = document.getElementById("pools-list");
  document.getElementById("pool-count-badge").textContent = `${state.pools.length}개`;

  if (state.pools.length === 0) {
    list.innerHTML = `<div class="card"><p class="muted">아직 열린 선물방이 없습니다. 오른쪽 상단 [+ 새 선물방 열기]로 시작해보세요!</p></div>`;
    return;
  }

  list.innerHTML = state.pools
    .map((p) => {
      const shareUrl = `${window.location.origin}/pool/${p.slug}`;
      const statusPill =
        p.status === "open"
          ? `<span class="pill">모금 중</span>`
          : `<span class="pill closed">마감됨</span>`;
      const dStr = p.days_left >= 0 ? `D-${p.days_left}` : `마감 ${Math.abs(p.days_left)}일 경과`;
      return `
        <div class="pool-card">
          <div class="pool-card-top">
            <div>
              ${statusPill}
              <span class="dday-pill">${dStr}</span>
            </div>
            <span class="badge ${p.unpaid_count > 0 ? "warn" : "ok"}">
              ${p.unpaid_count > 0 ? `미입금 ${p.unpaid_count}명` : "전원 입금 완료"}
            </span>
          </div>
          <h3>🎁 ${escapeHtml(p.recipient_name)} - ${escapeHtml(p.gift_title)}</h3>
          <div class="pool-meta">마감일 ${escapeHtml(p.deadline)} · 총무 ${escapeHtml(p.organizer_name)}</div>
          <div class="pool-stats">
            <span>목표 <strong>${won(p.target_amount)}</strong></span>
            <span>참여 <strong>${p.participant_count}명</strong></span>
            <span>1인당 <strong style="color:var(--primary-dark)">${won(p.per_person_amount)}</strong></span>
          </div>
          <div class="pool-actions">
            <button class="btn btn-primary btn-sm" onclick="navigate('/pool/${escapeHtml(p.slug)}')">방 들어가기</button>
            <button class="btn btn-outline btn-sm" onclick="copyText('${escapeHtml(shareUrl)}', '초대 링크를 복사했습니다!')">🔗 초대 링크 복사</button>
            <button class="btn btn-danger-ghost" onclick="deletePool('${escapeHtml(p.slug)}')">삭제</button>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderFriendsList() {
  const list = document.getElementById("friends-list");
  document.getElementById("friend-count-badge").textContent = `${state.friends.length}명`;

  if (state.friends.length === 0) {
    list.innerHTML = `<div class="card"><p class="muted">등록된 친구가 없습니다.</p></div>`;
    return;
  }

  list.innerHTML = state.friends
    .map((f) => {
      const badgeCls = f.days_until <= 14 ? "urgent" : "";
      const dText = f.days_until === 0 ? "오늘!" : `D-${f.days_until}`;
      return `
        <div class="friend-card">
          <div class="friend-info">
            <strong>${escapeHtml(f.name)} (${f.birth_month}/${f.birth_day})</strong>
            <span>${escapeHtml(f.memo || f.contact || "메모 없음")}</span>
          </div>
          <div class="friend-right">
            <span class="badge ${badgeCls}">${dText}</span>
            <button class="btn btn-outline btn-sm" onclick="openPoolModalByFriendId(${f.id})">모금</button>
            <button class="btn btn-danger-ghost" onclick="deleteFriend(${f.id})">✕</button>
          </div>
        </div>
      `;
    })
    .join("");
}

async function deleteFriend(id) {
  if (!confirm("이 친구를 목록에서 삭제할까요?")) return;
  try {
    await api(`/api/friends/${id}`, { method: "DELETE" });
    showToast("삭제되었습니다.");
    await loadDashboard();
  } catch (err) {
    showToast(err.message);
  }
}

async function deletePool(slug) {
  if (!confirm("이 선물방을 삭제할까요?")) return;
  try {
    await api(`/api/pools/${slug}`, { method: "DELETE" });
    showToast("선물방이 삭제되었습니다.");
    await loadDashboard();
  } catch (err) {
    showToast(err.message);
  }
}

// ---------- Pool Detail ----------

async function loadPoolDetail(slug) {
  try {
    const pool = await api(`/api/pools/${slug}`);
    state.currentPool = pool;
    renderPoolDetail(pool);
  } catch (err) {
    showToast(err.message);
    navigate("/");
  }
}

function renderPoolDetail(p) {
  document.getElementById("pool-recipient-guard").textContent = p.recipient_name;
  document.getElementById("pool-title").textContent = p.gift_title;
  document.getElementById("pool-recipient").textContent = p.recipient_name;
  document.getElementById("pool-organizer").textContent = p.organizer_name;
  document.getElementById("pool-deadline").textContent = p.deadline;

  const statusPill = document.getElementById("pool-status-pill");
  statusPill.textContent = p.status === "open" ? "모금 중" : "모금 마감";
  statusPill.className = p.status === "open" ? "pill" : "pill closed";

  const ddayPill = document.getElementById("pool-dday-pill");
  ddayPill.textContent = p.days_left > 0 ? `D-${p.days_left}` : p.days_left === 0 ? "D-DAY" : `마감 ${Math.abs(p.days_left)}일 지남`;

  document.getElementById("pool-target").textContent = won(p.target_amount);
  document.getElementById("pool-count").textContent = `${p.participant_count}명`;
  document.getElementById("pool-per-person").textContent = won(p.per_person_amount);

  // Show what happens if 1 more person joins
  const nextCount = p.participant_count + 1;
  const nextPer = Math.ceil(p.target_amount / nextCount / p.round_unit) * p.round_unit;
  document.getElementById("next-person-hint").textContent =
    p.participant_count > 0
      ? `💡 1명 더 참여하면(${nextCount}명) 1인당 부담금이 ${won(nextPer)}으로 줄어듭니다!`
      : `💡 첫 번째로 참여해 보세요!`;

  const pct = Math.min(100, Math.round((p.confirmed_total / p.target_amount) * 100));
  document.getElementById("pool-confirmed-total").textContent = won(p.confirmed_total);
  document.getElementById("pool-progress-pct").textContent = `${pct}%`;
  document.getElementById("pool-progress-fill").style.width = `${pct}%`;

  const toggleBtn = document.getElementById("btn-toggle-pool-status");
  toggleBtn.textContent = p.status === "open" ? "모금 마감하기" : "모금 다시 열기";

  const joinCard = document.getElementById("join-card");
  joinCard.classList.toggle("hidden", p.status !== "open");

  const unpaidBadge = document.getElementById("unpaid-badge");
  unpaidBadge.textContent = p.unpaid_count > 0 ? `미입금 ${p.unpaid_count}명` : "전원 입금 완료";
  unpaidBadge.className = p.unpaid_count > 0 ? "badge warn" : "badge ok";

  // Participants
  const pList = document.getElementById("participants-list");
  if (p.participants.length === 0) {
    pList.innerHTML = `<p class="muted">아직 참여자가 없습니다.</p>`;
  } else {
    pList.innerHTML = p.participants
      .map((part) => {
        let statusTag = `<span class="badge warn">⏳ 미입금</span>`;
        if (part.payment_status === "self_reported") statusTag = `<span class="badge" style="background:#dbeafe;color:#1e40af;">🟡 송금 보고됨</span>`;
        if (part.payment_status === "confirmed") statusTag = `<span class="badge ok">✅ 입금 확인</span>`;

        return `
          <div class="participant-row">
            <div class="p-left">
              <span class="p-name">${escapeHtml(part.name)}</span>
              ${part.note ? `<span class="p-note">${escapeHtml(part.note)}</span>` : ""}
            </div>
            <div class="p-right">
              ${statusTag}
              ${
                part.payment_status === "pending"
                  ? `<button class="btn btn-outline btn-sm" onclick="setPaymentStatus(${part.id}, 'self_reported')">입금 완료</button>`
                  : ""
              }
              ${
                part.payment_status !== "confirmed"
                  ? `<button class="btn btn-primary btn-sm" onclick="setPaymentStatus(${part.id}, 'confirmed')">총무 확인</button>`
                  : `<button class="btn btn-ghost btn-sm" onclick="setPaymentStatus(${part.id}, 'pending')">미입금으로</button>`
              }
              <button class="btn btn-danger-ghost" onclick="removeParticipant(${part.id})">✕</button>
            </div>
          </div>
        `;
      })
      .join("");
  }

  // Pay buttons
  const payWrap = document.getElementById("pay-buttons");
  const btns = [];
  if (p.toss_link) {
    if (p.toss_link.includes("/example")) {
      btns.push(`<button type="button" class="btn btn-toss" onclick="handleSamplePayLink('토스')">💙 토스로 ${won(p.per_person_amount)} 송금하기 (샘플)</button>`);
    } else {
      let tossUrl = p.toss_link.trim().replace(/\/+$/, "");
      if (/^https?:\/\/toss\.me\/[^/]+$/i.test(tossUrl)) {
        tossUrl = `${tossUrl}/${p.per_person_amount}`;
      }
      btns.push(`<a href="${escapeHtml(tossUrl)}" target="_blank" rel="noopener" class="btn btn-toss">💙 토스로 ${won(p.per_person_amount)} 송금하기</a>`);
    }
  }
  if (p.kakaopay_link) {
    if (p.kakaopay_link.includes("/example")) {
      btns.push(`<button type="button" class="btn btn-kakao" onclick="handleSamplePayLink('카카오페이')">💛 카카오페이로 ${won(p.per_person_amount)} 송금하기 (샘플)</button>`);
    } else {
      btns.push(`<a href="${escapeHtml(p.kakaopay_link)}" target="_blank" rel="noopener" class="btn btn-kakao">💛 카카오페이로 ${won(p.per_person_amount)} 송금하기</a>`);
    }
  }
  if (p.bank_account) {
    btns.push(`<button class="btn btn-bank" onclick="copyText('${escapeHtml(p.bank_account)}', '계좌번호를 복사했습니다!')">🏦 계좌 복사 (${escapeHtml(p.bank_account)})</button>`);
  }
  if (btns.length === 0) {
    btns.push(`<p class="muted">등록된 송금 링크가 없습니다. [⚙️ 방 설정 수정]에서 등록해 주세요.</p>`);
  }
  payWrap.innerHTML = btns.join("");

  // Reminder
  document.getElementById("reminder-textarea").value = p.reminder_text || "";
  const webhookBtn = document.getElementById("btn-send-webhook");
  webhookBtn.classList.toggle("hidden", !p.webhook_url);
}

async function setPaymentStatus(participantId, status) {
  const slug = state.currentPool.slug;
  try {
    const updated = await api(`/api/pools/${slug}/participants/${participantId}`, {
      method: "PATCH",
      body: JSON.stringify({ payment_status: status }),
    });
    state.currentPool = updated;
    renderPoolDetail(updated);
    showToast(status === "confirmed" ? "입금이 확인되었습니다!" : status === "self_reported" ? "송금 완료로 표시되었습니다." : "미입금으로 변경되었습니다.");
  } catch (err) {
    showToast(err.message);
  }
}

async function removeParticipant(participantId) {
  if (!confirm("이 참여자를 목록에서 제외할까요?")) return;
  const slug = state.currentPool.slug;
  try {
    const updated = await api(`/api/pools/${slug}/participants/${participantId}`, { method: "DELETE" });
    state.currentPool = updated;
    renderPoolDetail(updated);
    showToast("참여자가 제외되었습니다.");
  } catch (err) {
    showToast(err.message);
  }
}

// ---------- Modals & Forms ----------

function openModal(id) {
  document.getElementById(id).classList.remove("hidden");
}
function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
}

function openPoolModalByFriendId(friendId) {
  const friend = state.friends.find((f) => f.id === friendId);
  if (friend) openPoolModalForFriend(friend);
}

function openPoolModalForFriend(friend) {
  document.getElementById("pool-form-friend-id").value = friend.id;
  document.getElementById("pool-form-recipient").value = friend.name;

  // Suggest deadline 2 days before next birthday
  const now = new Date();
  let bYear = now.getFullYear();
  let bDate = new Date(bYear, friend.birth_month - 1, friend.birth_day);
  if (bDate < new Date(now.getFullYear(), now.getMonth(), now.getDate())) {
    bDate = new Date(bYear + 1, friend.birth_month - 1, friend.birth_day);
  }
  bDate.setDate(bDate.getDate() - 2);
  const yyyy = bDate.getFullYear();
  const mm = String(bDate.getMonth() + 1).padStart(2, "0");
  const dd = String(bDate.getDate()).padStart(2, "0");
  document.getElementById("pool-form-deadline").value = `${yyyy}-${mm}-${dd}`;

  openModal("modal-pool");
}

// ---------- Event Listeners ----------

document.addEventListener("DOMContentLoaded", () => {
  document.getElementById("nav-home").onclick = (e) => {
    e.preventDefault();
    navigate("/");
  };
  document.getElementById("btn-back-dashboard").onclick = () => navigate("/");

  document.getElementById("btn-open-friend-modal").onclick = () => openModal("modal-friend");
  document.getElementById("btn-open-pool-modal").onclick = () => {
    document.getElementById("form-pool").reset();
    document.getElementById("pool-form-friend-id").value = "";
    openModal("modal-pool");
  };

  document.querySelectorAll("[data-close]").forEach((btn) => {
    btn.onclick = () => closeModal(btn.getAttribute("data-close"));
  });

  document.getElementById("form-friend").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api("/api/friends", {
        method: "POST",
        body: JSON.stringify({
          name: fd.get("name"),
          birth_month: Number(fd.get("birth_month")),
          birth_day: Number(fd.get("birth_day")),
          contact: fd.get("contact") || "",
          memo: fd.get("memo") || "",
        }),
      });
      e.target.reset();
      closeModal("modal-friend");
      showToast("친구 생일이 등록되었습니다!");
      if (window.location.pathname === "/") await loadDashboard();
    } catch (err) {
      showToast(err.message);
    }
  };

  document.getElementById("form-pool").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const friendIdRaw = fd.get("recipient_friend_id");
    try {
      const created = await api("/api/pools", {
        method: "POST",
        body: JSON.stringify({
          recipient_name: fd.get("recipient_name"),
          recipient_friend_id: friendIdRaw ? Number(friendIdRaw) : null,
          gift_title: fd.get("gift_title"),
          target_amount: Number(fd.get("target_amount")),
          round_unit: Number(fd.get("round_unit")),
          deadline: fd.get("deadline"),
          organizer_name: fd.get("organizer_name"),
          toss_link: fd.get("toss_link") || "",
          kakaopay_link: fd.get("kakaopay_link") || "",
          bank_account: fd.get("bank_account") || "",
          webhook_url: fd.get("webhook_url") || "",
        }),
      });
      e.target.reset();
      closeModal("modal-pool");
      showToast("선물방이 생성되었습니다!");
      navigate(`/pool/${created.slug}`);
    } catch (err) {
      showToast(err.message);
    }
  };

  document.getElementById("form-join-pool").onsubmit = async (e) => {
    e.preventDefault();
    const name = document.getElementById("join-name").value.trim();
    const note = document.getElementById("join-note").value.trim();
    if (!name || !state.currentPool) return;
    try {
      const updated = await api(`/api/pools/${state.currentPool.slug}/join`, {
        method: "POST",
        body: JSON.stringify({ name, note }),
      });
      e.target.reset();
      state.currentPool = updated;
      renderPoolDetail(updated);
      showToast("참여 완료! 1인당 금액이 자동 계산되었습니다.");
    } catch (err) {
      showToast(err.message);
    }
  };

  document.getElementById("btn-copy-pool-link").onclick = () => {
    copyText(window.location.href, "초대 링크를 복사했습니다! 단톡방에 공유해보세요.");
  };

  document.getElementById("btn-copy-reminder").onclick = () => {
    const text = document.getElementById("reminder-textarea").value;
    copyText(text, "카톡용 리마인드 문구를 복사했습니다!");
  };

  document.getElementById("btn-send-webhook").onclick = async () => {
    if (!state.currentPool) return;
    try {
      const res = await api(`/api/pools/${state.currentPool.slug}/remind`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      showToast(res.sent_webhook ? "웹훅으로 리마인드를 발송했습니다!" : res.detail);
    } catch (err) {
      showToast(err.message);
    }
  };

  document.getElementById("btn-toggle-pool-status").onclick = async () => {
    if (!state.currentPool) return;
    const nextStatus = state.currentPool.status === "open" ? "closed" : "open";
    try {
      const updated = await api(`/api/pools/${state.currentPool.slug}`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      state.currentPool = updated;
      renderPoolDetail(updated);
      showToast(nextStatus === "closed" ? "모금이 마감되었습니다." : "모금이 다시 열렸습니다.");
    } catch (err) {
      showToast(err.message);
    }
  };

  document.getElementById("btn-edit-pool").onclick = openEditPoolModal;

  document.getElementById("form-edit-pool").onsubmit = async (e) => {
    e.preventDefault();
    if (!state.currentPool) return;
    try {
      const updated = await api(`/api/pools/${state.currentPool.slug}`, {
        method: "PATCH",
        body: JSON.stringify({
          gift_title: document.getElementById("edit-pool-title").value.trim(),
          target_amount: Number(document.getElementById("edit-pool-target").value),
          deadline: document.getElementById("edit-pool-deadline").value,
          toss_link: document.getElementById("edit-pool-toss").value.trim(),
          kakaopay_link: document.getElementById("edit-pool-kakao").value.trim(),
          bank_account: document.getElementById("edit-pool-bank").value.trim(),
          webhook_url: document.getElementById("edit-pool-webhook").value.trim(),
        }),
      });
      state.currentPool = updated;
      renderPoolDetail(updated);
      closeModal("modal-edit-pool");
      showToast("선물방 설정이 저장되었습니다!");
    } catch (err) {
      showToast(err.message);
    }
  };

  renderRoute();
});

function openEditPoolModal() {
  const p = state.currentPool;
  if (!p) return;
  document.getElementById("edit-pool-title").value = p.gift_title || "";
  document.getElementById("edit-pool-target").value = p.target_amount || 0;
  document.getElementById("edit-pool-deadline").value = p.deadline || "";
  document.getElementById("edit-pool-toss").value = p.toss_link || "";
  document.getElementById("edit-pool-kakao").value = p.kakaopay_link || "";
  document.getElementById("edit-pool-bank").value = p.bank_account || "";
  document.getElementById("edit-pool-webhook").value = p.webhook_url || "";
  openModal("modal-edit-pool");
}

function handleSamplePayLink(provider) {
  showToast(`샘플 ${provider} 링크입니다. [⚙️ 방 설정 수정]에서 실제 링크를 입력해 주세요!`);
  openEditPoolModal();
}
