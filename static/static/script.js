const $ = (selector) => document.querySelector(selector);
const choreList = $("#chore-list");
let chores = [], members = [], shoppingItems = [], expenses = [], currentFilter = "all", currentView = "overview";
let calendarCursor = new Date();
let selectedCalendarDate = new Date().toISOString().slice(0, 10);
let me = null, households = [], activeHousehold = null;

async function api(url, options = {}) {
  const response = await fetch(url, { headers: { "Content-Type": "application/json" }, ...options });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong. Please try again.");
  return data;
}
const send = (url, method, body) => api(url, { method, body: JSON.stringify(body) });
const escapeText = (value) => String(value ?? "");
function showMessage(message, error = false) { const el = $("#workspace-message"); el.textContent = message; el.style.color = error ? "#b34e45" : "var(--green)"; }
function formatDate(value, options = { month: "short", day: "numeric" }) { if (!value) return "No due date"; return new Intl.DateTimeFormat(undefined, options).format(new Date(`${value}T00:00:00`)); }
function money(value) { return new Intl.NumberFormat("en-KE", { style: "currency", currency: "KES" }).format(Number(value || 0)); }
function activeIsHousehold() { return Boolean(activeHousehold); }

async function initialize() {
  $("#today-label").textContent = new Intl.DateTimeFormat(undefined, { weekday: "short", month: "short", day: "numeric" }).format(new Date());
  try {
    const data = await api("/api/me"); me = data.user; households = data.households; activeHousehold = households.find(h => String(h.id) === String(data.active_household_id)) || null;
    renderWorkspaceOptions(data.active_household_id);
    await refreshAll();
    const preference = await api("/api/preferences").catch(() => null);
    if (preference?.theme === "dark") setTheme("dark", false);
  } catch (error) { showMessage(error.message, true); }
}
function renderWorkspaceOptions(activeId) {
  const select = $("#workspace-select"); select.replaceChildren(new Option("My personal space", "personal"));
  households.forEach(h => select.add(new Option(h.name, h.id)));
  select.value = activeId ? String(activeId) : "personal";
  activeHousehold = households.find(h => String(h.id) === select.value) || null;
  document.querySelectorAll(".household-nav").forEach(el => el.classList.toggle("disabled-nav", !activeHousehold));
  $("#invite-code-display").textContent = activeHousehold?.invite_code || "—";
  $("#assignee-wrap").classList.toggle("hidden", !activeHousehold);
  $("#workspace-message").textContent = activeHousehold ? `Sharing ${activeHousehold.name} with your household.` : "Your personal space is private to your account.";
}
$("#workspace-select").addEventListener("change", async e => {
  try { await send("/api/households/select", "POST", { household_id: e.target.value }); activeHousehold = households.find(h => String(h.id) === e.target.value) || null; renderWorkspaceOptions(activeHousehold?.id); await refreshAll(); if (["members","shopping","budget"].includes(currentView) && !activeHousehold) switchView("overview"); }
  catch (err) { showMessage(err.message, true); }
});
async function refreshAll() {
  chores = await api("/api/chores");
  renderChores(); renderCalendar(); await loadDashboard(); await loadActivity();
  if (activeHousehold) { await loadMembers(); await loadShopping(); await loadExpenses(); } else { members=[]; shoppingItems=[]; expenses=[]; }
  renderAssignees();
}

// Navigation and workspace creation/joining.
function switchView(view) {
  if (["members","shopping","budget"].includes(view) && !activeHousehold) { showMessage("Create or join a household to use this feature.", true); return; }
  currentView = view;
  document.querySelectorAll(".view").forEach(el => el.classList.toggle("active", el.id === `view-${view}`));
  document.querySelectorAll(".nav-item[data-view]").forEach(el => el.classList.toggle("active", el.dataset.view === view));
  const titles = { overview:"A little progress goes a long way.", chores:"Every little win counts.", calendar:"A clearer view of your days.", members:"Good things are better shared.", shopping:"The little things to pick up.", budget:"A thoughtful look at spending.", activity:"Look how far you’ve come.", settings:"Make Little Wins your own." };
  $("#page-title").textContent = titles[view] || "Little Wins";
  if (view === "calendar") renderCalendar();
  if (view === "members" && activeHousehold) loadMembers();
  if (view === "shopping" && activeHousehold) loadShopping();
  if (view === "budget" && activeHousehold) loadExpenses();
}
document.querySelectorAll(".nav-item[data-view]").forEach(button => button.addEventListener("click", () => switchView(button.dataset.view)));
document.querySelectorAll("[data-goto]").forEach(button => button.addEventListener("click", () => switchView(button.dataset.goto)));

// Dashboard metrics, upcoming items and category breakdown.
async function loadDashboard() {
  const stats = await api("/api/dashboard");
  $("#stat-done").textContent = stats.done; $("#stat-total").textContent = stats.total;
  $("#stat-pending").textContent = stats.total - stats.done; $("#stat-overdue").textContent = stats.overdue;
  $("#stat-points").textContent = stats.done * 10; $("#stat-progress").style.width = `${stats.completion_rate}%`;
  $("#completion-rate").textContent = `${stats.completion_rate}%`; $("#legend-done").textContent = stats.done; $("#legend-pending").textContent = stats.total - stats.done;
  $("#completion-donut").style.background = `conic-gradient(var(--green) ${stats.completion_rate}%, #e9eee5 0)`;
  const pending = chores.filter(c => !c.completed && c.due_date).sort((a,b)=>a.due_date.localeCompare(b.due_date)).slice(0,4);
  const upcoming = $("#upcoming-list"); upcoming.replaceChildren();
  if (!pending.length) upcoming.innerHTML = '<div class="empty-small">No dated chores coming up. Enjoy the breathing room.</div>';
  pending.forEach(c => { const row=document.createElement("div");row.className="compact-row";row.innerHTML=`<span class="compact-marker">☷</span><div class="compact-copy"><strong></strong><small></small></div>`;row.querySelector("strong").textContent=c.title;row.querySelector("small").textContent=`${formatDate(c.due_date)} · ${c.priority} priority`;upcoming.append(row); });
  $("#category-breakdown").replaceChildren();
  const cats = stats.categories || []; if (!cats.length) $("#category-breakdown").innerHTML='<span class="empty-small">Add chores to see your breakdown.</span>';
  cats.forEach(c=>{const wrap=document.createElement("div");wrap.className="category-meter";wrap.innerHTML=`<div><span>${c.category}</span><b>${c.count}</b></div><div class="meter-track"><i></i></div>`;wrap.querySelector("i").style.width=`${Math.round(c.count/Math.max(stats.total,1)*100)}%`;$("#category-breakdown").append(wrap);});
  $("#nav-chore-count").textContent = stats.total - stats.done;
}

// Chore CRUD, search, filters and assignment.
function visibleChores() {
  const query = $("#chore-search").value.trim().toLowerCase(), priority = $("#priority-filter").value;
  return chores.filter(c => (currentFilter === "all" || (currentFilter === "active" ? !c.completed : c.completed)) && (priority === "all" || c.priority === priority) && (!query || `${c.title} ${c.description} ${c.category}`.toLowerCase().includes(query)));
}
function renderChores() {
  if (!choreList) return; choreList.replaceChildren();
  const shown = visibleChores(); $("#list-count").textContent = `${shown.length} ${shown.length === 1 ? "chore" : "chores"}`;
  $("#chores-summary").textContent = `${chores.filter(c=>!c.completed).length} still to do · ${chores.filter(c=>c.completed).length} completed`;
  if (!shown.length) { const empty=document.createElement("div");empty.className="empty-state";empty.innerHTML="<strong>Nothing on this list just yet</strong>Your next little win can start with one small task.";choreList.append(empty);return; }
  shown.forEach(chore=>choreList.append(makeChoreCard(chore)));
}
function makeChoreCard(chore) {
  const article=document.createElement("article");article.className=`chore-item${chore.completed?" completed":""}`;
  const check=document.createElement("button");check.className="check-button";check.type="button";check.textContent=chore.completed?"✓":"";check.setAttribute("aria-label",chore.completed?"Mark as not done":"Mark as done");
  check.addEventListener("click",async()=>{try{await send(`/api/chores/${chore.id}`,"PATCH",{completed:!chore.completed});await refreshAll();}catch(e){showMessage(e.message,true);}});
  const content=document.createElement("div");content.className="chore-content";const title=document.createElement("p");title.className="chore-title";title.textContent=chore.title;content.append(title);
  if(chore.description){const d=document.createElement("p");d.className="chore-description";d.textContent=chore.description;content.append(d);}
  const meta=document.createElement("div");meta.className="chore-meta";
  [[chore.priority,`pill ${chore.priority}`],[chore.category, "pill category"],[chore.recurrence!=="none"?`Repeats ${chore.recurrence}`:"", "pill"]].filter(x=>x[0]).forEach(([txt,cls])=>{const span=document.createElement("span");span.className=cls;span.textContent=txt;meta.append(span);});
  if(chore.assigned_name){const span=document.createElement("span");span.className="pill";span.textContent=`For ${chore.assigned_name}`;meta.append(span);}content.append(meta);
  const due=document.createElement("span");due.className="due-date";due.textContent=chore.due_date?formatDate(chore.due_date):"No date";
  const actions=document.createElement("div");actions.className="chore-actions";const edit=document.createElement("button");edit.className="chore-action";edit.textContent="✎";edit.title="Edit chore";edit.addEventListener("click",()=>openChoreForm(chore));
  const del=document.createElement("button");del.className="chore-action";del.textContent="×";del.title="Delete chore";del.addEventListener("click",async()=>{if(!confirm(`Delete “${chore.title}”?`))return;try{await api(`/api/chores/${chore.id}`,{method:"DELETE"});await refreshAll();}catch(e){showMessage(e.message,true);}});actions.append(edit,del);article.append(check,content,due,actions);return article;
}
function renderAssignees(){const select=$("#chore-assignee");if(!select)return;select.replaceChildren(new Option("Unassigned",""));members.forEach(m=>select.add(new Option(m.name,m.id)));}
function openChoreForm(chore=null){$("#chore-form").classList.remove("hidden");$("#form-title").textContent=chore?"Edit this little win":"What needs doing?";$("#edit-chore-id").value=chore?.id||"";$("#chore-title").value=chore?.title||"";$("#chore-description").value=chore?.description||"";$("#chore-priority").value=chore?.priority||"medium";$("#chore-category").value=chore?.category||"other";$("#chore-date").value=chore?.due_date||"";$("#chore-recurrence").value=chore?.recurrence||"none";$("#chore-assignee").value=chore?.assigned_to||"";$("#form-error").textContent="";$("#save-chore").textContent=chore?"Save changes":"Save chore";$("#chore-title").focus();}
$("#show-chore-form").addEventListener("click",()=>openChoreForm());$("#cancel-chore").addEventListener("click",()=>$("#chore-form").classList.add("hidden"));
$("#chore-form").addEventListener("submit",async e=>{e.preventDefault();const id=$("#edit-chore-id").value;const payload={title:$("#chore-title").value,description:$("#chore-description").value,priority:$("#chore-priority").value,category:$("#chore-category").value,due_date:$("#chore-date").value||null,recurrence:$("#chore-recurrence").value,assigned_to:$("#chore-assignee").value||null};try{if(id)await send(`/api/chores/${id}`,"PATCH",payload);else await send("/api/chores","POST",payload);$("#chore-form").reset();$("#chore-form").classList.add("hidden");await refreshAll();}catch(err){$("#form-error").textContent=err.message;}});
document.querySelectorAll(".filter-button[data-filter]").forEach(b=>b.addEventListener("click",()=>{currentFilter=b.dataset.filter;document.querySelectorAll(".filter-button[data-filter]").forEach(x=>x.classList.toggle("active",x===b));renderChores();}));
$("#chore-search").addEventListener("input",renderChores);$("#priority-filter").addEventListener("change",renderChores);

// Month calendar and selected-day detail.
function renderCalendar(){const grid=$("#calendar-grid");if(!grid)return;grid.replaceChildren();const year=calendarCursor.getFullYear(),month=calendarCursor.getMonth();$("#calendar-month").textContent=new Intl.DateTimeFormat(undefined,{month:"long",year:"numeric"}).format(calendarCursor);["Sun","Mon","Tue","Wed","Thu","Fri","Sat"].forEach(d=>{const el=document.createElement("div");el.className="calendar-weekday";el.textContent=d;grid.append(el);});const first=new Date(year,month,1),start=first.getDay(),days=new Date(year,month+1,0).getDate(),prevDays=new Date(year,month,0).getDate();for(let i=0;i<42;i++){let day,cellMonth=month,cellYear=year,muted=false;if(i<start){day=prevDays-start+i+1;cellMonth=month-1;muted=true;}else if(i>=start+days){day=i-(start+days)+1;cellMonth=month+1;muted=true;}else day=i-start+1;if(cellMonth<0){cellMonth=11;cellYear--;}if(cellMonth>11){cellMonth=0;cellYear++;}const key=`${cellYear}-${String(cellMonth+1).padStart(2,"0")}-${String(day).padStart(2,"0")}`;const cell=document.createElement("button");cell.type="button";cell.className=`calendar-day${muted?" muted":""}${key===new Date().toISOString().slice(0,10)?" today":""}${key===selectedCalendarDate?" selected":""}`;cell.textContent=day;const count=chores.filter(c=>c.due_date===key).length;if(count){const dot=document.createElement("i");cell.append(dot);if(count>1){const small=document.createElement("small");small.textContent=`${count} tasks`;cell.append(small);}}cell.addEventListener("click",()=>{selectedCalendarDate=key;renderCalendar();renderSelectedDay();});grid.append(cell);}renderSelectedDay();}
function renderSelectedDay(){const title=$("#selected-date-title"),list=$("#selected-day-list");if(!title||!list)return;title.textContent=formatDate(selectedCalendarDate,{weekday:"long",month:"long",day:"numeric",year:"numeric"});list.replaceChildren();const dayChores=chores.filter(c=>c.due_date===selectedCalendarDate);if(!dayChores.length){list.innerHTML='<span class="empty-small">No chores scheduled for this day.</span>';return;}dayChores.forEach(c=>{const row=document.createElement("div");row.className="compact-row";row.innerHTML='<span class="compact-marker">☷</span><div class="compact-copy"><strong></strong><small></small></div>';row.querySelector("strong").textContent=c.title;row.querySelector("small").textContent=c.completed?"Completed":`${c.priority} priority`;list.append(row);});}
$("#prev-month").addEventListener("click",()=>{calendarCursor.setMonth(calendarCursor.getMonth()-1);renderCalendar();});$("#next-month").addEventListener("click",()=>{calendarCursor.setMonth(calendarCursor.getMonth()+1);renderCalendar();});

// Household member management.
async function loadMembers(){try{members=await api("/api/members");const list=$("#member-list");list.replaceChildren();members.forEach(m=>{const card=document.createElement("article");card.className="member-card";const top=document.createElement("div");top.className="member-top";const avatar=document.createElement("div");avatar.className="avatar";avatar.textContent=m.name.slice(0,1).toUpperCase();const text=document.createElement("div");const name=document.createElement("strong");name.textContent=m.name;const email=document.createElement("small");email.textContent=m.email;text.append(name,email);top.append(avatar,text);card.append(top);const stats=document.createElement("div");stats.className="member-stats";stats.innerHTML=`<span><b>${m.completed_count}</b> done</span><span><b>${m.pending_count}</b> pending</span><span>${m.role}</span>`;card.append(stats);if(activeHousehold?.role==="owner"&&m.id!==me.id){const remove=document.createElement("button");remove.className="row-delete";remove.textContent="Remove member";remove.addEventListener("click",async()=>{if(!confirm(`Remove ${m.name} from this household? Their assigned chores will become unassigned.`))return;try{await api(`/api/members/${m.id}`,{method:"DELETE"});await loadMembers();await refreshAll();}catch(e){showMessage(e.message,true);}});card.append(remove);}list.append(card);});renderAssignees();}catch(e){showMessage(e.message,true);}}
$("#copy-invite").addEventListener("click",async()=>{if(!activeHousehold)return;try{await navigator.clipboard.writeText(activeHousehold.invite_code);showMessage("Invite code copied. Share it with someone you trust.");}catch{showMessage(`Your invite code is ${activeHousehold.invite_code}`);}});

// Shared shopping list.
async function loadShopping(){shoppingItems=await api("/api/shopping");renderShopping();}
function renderShopping(){const list=$("#shopping-list");list.replaceChildren();$("#shopping-count").textContent=`${shoppingItems.filter(i=>!i.purchased).length} left`;if(!shoppingItems.length){list.innerHTML='<div class="empty-small">Your shared shopping list is empty.</div>';return;}shoppingItems.forEach(item=>{const row=document.createElement("div");row.className=`shopping-row${item.purchased?" purchased":""}`;const check=document.createElement("input");check.type="checkbox";check.checked=item.purchased;check.addEventListener("change",async()=>{await send(`/api/shopping/${item.id}`,"PATCH",{purchased:check.checked});await loadShopping();});const name=document.createElement("span");name.className="shopping-name";name.textContent=item.name;const qty=document.createElement("span");qty.className="shopping-qty";qty.textContent=`Qty: ${item.quantity}`;const del=document.createElement("button");del.className="row-delete";del.textContent="×";del.addEventListener("click",async()=>{await api(`/api/shopping/${item.id}`,{method:"DELETE"});await loadShopping();});row.append(check,name,qty,del);list.append(row);});}
$("#shopping-form").addEventListener("submit",async e=>{e.preventDefault();try{await send("/api/shopping","POST",{name:$("#shopping-name").value,quantity:$("#shopping-quantity").value||"1"});$("#shopping-form").reset();$("#shopping-quantity").value="1";await loadShopping();}catch(err){showMessage(err.message,true);}});

// Household expenses and totals.
async function loadExpenses(){expenses=await api("/api/expenses");renderExpenses();}
function renderExpenses(){const list=$("#expense-list");list.replaceChildren();const total=expenses.reduce((sum,e)=>sum+Number(e.amount),0);$("#expense-total").textContent=money(total);if(!expenses.length){list.innerHTML='<div class="empty-small">No expenses recorded yet.</div>';return;}expenses.forEach(e=>{const row=document.createElement("div");row.className="expense-row";const copy=document.createElement("div");copy.className="compact-copy";const title=document.createElement("strong");title.textContent=e.title;const sub=document.createElement("small");sub.textContent=`${e.category} · ${formatDate(e.spent_on)} · ${e.added_by_name}`;copy.append(title,sub);const amount=document.createElement("strong");amount.textContent=money(e.amount);const del=document.createElement("button");del.className="row-delete";del.textContent="×";del.title="Delete expense";del.addEventListener("click",async()=>{if(!confirm("Delete this expense record?"))return;try{await api(`/api/expenses/${e.id}`,{method:"DELETE"});await loadExpenses();}catch(err){showMessage(err.message,true);}});row.append(copy,amount,del);list.append(row);});}
$("#expense-date").value=new Date().toISOString().slice(0,10);
$("#expense-form").addEventListener("submit",async e=>{e.preventDefault();try{await send("/api/expenses","POST",{title:$("#expense-title").value,amount:$("#expense-amount").value,category:$("#expense-category").value,spent_on:$("#expense-date").value});$("#expense-form").reset();$("#expense-date").value=new Date().toISOString().slice(0,10);await loadExpenses();}catch(err){showMessage(err.message,true);}});

// Activity feed and profile settings.
async function loadActivity(){try{const items=await api("/api/activity"),list=$("#activity-list");list.replaceChildren();if(!items.length){list.innerHTML='<div class="empty-small">Your activity will show up here as you make progress.</div>';return;}items.forEach(item=>{const row=document.createElement("div");row.className="activity-row";const icon=document.createElement("span");icon.className="compact-marker";icon.textContent=item.action==="completed"?"✓":item.action==="created"?"＋":"↻";const copy=document.createElement("div");copy.className="compact-copy";const strong=document.createElement("strong");strong.textContent=`${item.name} ${item.action} a chore`;const small=document.createElement("small");small.textContent=item.details;copy.append(strong,small);const time=document.createElement("time");time.textContent=new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(new Date(item.created_at));row.append(icon,copy,time);list.append(row);});}catch(e){showMessage(e.message,true);}}
$("#profile-form").addEventListener("submit",async e=>{e.preventDefault();try{const result=await send("/api/profile","PATCH",{name:$("#profile-name").value});$("#sidebar-user-name").textContent=result.name;$("#profile-message").textContent="Your profile has been updated.";}catch(err){$("#profile-message").textContent=err.message;}});
function setTheme(theme,save=true){document.body.classList.toggle("dark",theme==="dark");$("#theme-toggle").textContent=theme==="dark"?"☀":"◐";$("#settings-theme").textContent=theme==="dark"?"Switch to light mode":"Switch to dark mode";if(save)send("/api/preferences","PATCH",{theme}).catch(e=>showMessage(e.message,true));}
let darkMode=false;$("#theme-toggle").addEventListener("click",()=>{darkMode=!document.body.classList.contains("dark");setTheme(darkMode?"dark":"light");});$("#settings-theme").addEventListener("click",()=>{darkMode=!document.body.classList.contains("dark");setTheme(darkMode?"dark":"light");});

// Reusable in-app text dialog (avoids browser-native prompt pop-ups).
function askInApp({ title, copy, label, placeholder, buttonText = "Continue", maxLength = 80 }) {
  const dialog = $("#app-dialog");
  const form = $("#app-dialog-form");
  const input = $("#app-dialog-input");
  $("#app-dialog-title").textContent = title;
  $("#app-dialog-copy").textContent = copy;
  $("#app-dialog-label").textContent = label;
  input.placeholder = placeholder || "";
  input.maxLength = maxLength;
  input.value = "";
  $("#app-dialog-submit").textContent = buttonText;
  $("#app-dialog-error").textContent = "";

  return new Promise(resolve => {
    const cleanup = () => {
      form.removeEventListener("submit", submit);
      $("#app-dialog-cancel").removeEventListener("click", cancel);
      dialog.removeEventListener("close", closed);
    };
    const finish = value => {
      cleanup();
      if (dialog.open) dialog.close();
      resolve(value);
    };
    const submit = event => {
      event.preventDefault();
      const value = input.value.trim();
      if (!value) {
        $("#app-dialog-error").textContent = "Please enter a value before continuing.";
        input.focus();
        return;
      }
      finish(value);
    };
    const cancel = () => finish(null);
    const closed = () => finish(null);
    form.addEventListener("submit", submit);
    $("#app-dialog-cancel").addEventListener("click", cancel);
    dialog.addEventListener("close", closed);
    dialog.showModal();
    window.setTimeout(() => input.focus(), 0);
  });
}

// Household creation and joining controls.
async function createHousehold() {
  const name = await askInApp({
    title: "Create your household",
    copy: "Give your shared space a name. You can invite people after creating it.",
    label: "Household name",
    placeholder: "e.g. The Njunje home",
    buttonText: "Create household"
  });
  if (!name) return;
  try {
    const h = await send("/api/households", "POST", { name });
    const data = await api("/api/me");
    households = data.households;
    renderWorkspaceOptions(h.id);
    await refreshAll();
    showMessage(`Household created. Invite code: ${h.invite_code}`);
    switchView("members");
  } catch (e) { showMessage(e.message, true); }
}
async function joinHousehold() {
  const invite_code = await askInApp({
    title: "Join a household",
    copy: "Enter the invite code shared by the household owner.",
    label: "Invite code",
    placeholder: "Enter invite code",
    buttonText: "Join household",
    maxLength: 30
  });
  if (!invite_code) return;
  try {
    const h = await send("/api/households/join", "POST", { invite_code });
    const data = await api("/api/me");
    households = data.households;
    renderWorkspaceOptions(h.id);
    await refreshAll();
    showMessage(`You joined ${h.name}.`);
    switchView("members");
  } catch (e) { showMessage(e.message, true); }
}
$("#create-household").addEventListener("click", createHousehold);
$("#join-household").addEventListener("click", joinHousehold);

// The profile avatar in the top bar opens the existing profile/settings view.
$("#profile-button").addEventListener("click", () => switchView("settings"));

initialize();
