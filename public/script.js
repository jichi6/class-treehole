'use strict';

/* ------------------------------------------------------------------ */
/* 本地浏览器身份：用于区分“谁点过赞”，同一浏览器只能点赞一次。         */
/* ------------------------------------------------------------------ */

const CLIENT_ID_KEY = 'treehole_client_id';

function createClientId() {
    if (window.crypto && typeof window.crypto.randomUUID === 'function') {
        return window.crypto.randomUUID();
    }
    return `client-${Date.now()}-${Math.random().toString(16).slice(2)}`;
}

function getClientId() {
    let clientId = '';
    try {
        clientId = localStorage.getItem(CLIENT_ID_KEY) || '';
    } catch (error) {
        clientId = '';
    }
    if (!clientId) {
        clientId = createClientId();
        try {
            localStorage.setItem(CLIENT_ID_KEY, clientId);
        } catch (error) {
            // 隐私模式下 localStorage 可能不可用，忽略即可。
        }
    }
    return clientId;
}

const clientId = getClientId();

/* ------------------------------------------------------------------ */
/* DOM 与状态                                                          */
/* ------------------------------------------------------------------ */

const msgInput = document.getElementById('msgInput');
const sendBtn = document.getElementById('sendBtn');
const msgList = document.getElementById('msgList');
const charCount = document.getElementById('charCount');
const syncTip = document.getElementById('syncTip');
const refreshBtn = document.getElementById('refreshBtn');

let msgData = [];
let lastPayload = null;
let isFirstRender = true;

// 记录哪些留言的回复框是展开的，以及尚未发送的草稿。
// 这样轮询刷新或重新渲染时，用户正在写的内容不会丢。
const openEditors = new Set();
const drafts = new Map();

/* ------------------------------------------------------------------ */
/* 渲染                                                                */
/* ------------------------------------------------------------------ */

function createNotice(text, className = 'empty-state') {
    const li = document.createElement('li');
    li.className = className;
    li.textContent = text;
    return li;
}

function renderMessages() {
    const fragment = document.createDocumentFragment();

    if (!Array.isArray(msgData) || msgData.length === 0) {
        fragment.appendChild(createNotice('还没有留言，来写下第一条吧 ✨'));
    } else {
        msgData.forEach((message) => {
            fragment.appendChild(createMessageCard(message));
        });
    }

    msgList.replaceChildren(fragment);
    isFirstRender = false;
}

function createMessageCard(message) {
    const li = document.createElement('li');
    li.className = 'message-card';
    li.dataset.id = String(message.id);
    if (!isFirstRender) {
        li.classList.add('no-anim');
    }

    const content = document.createElement('p');
    content.className = 'msg-content';
    content.textContent = message.content;

    const meta = document.createElement('div');
    meta.className = 'msg-meta';

    const info = document.createElement('div');
    info.className = 'msg-info';

    const time = document.createElement('span');
    time.className = 'time';
    time.textContent = message.time;

    const location = document.createElement('span');
    location.className = 'msg-location';
    const ipText = message.ip ? message.ip : '未记录';
    const provinceText = message.province ? message.province : '未知';
    location.textContent = `IP：${ipText} · 属地：${provinceText}`;

    info.appendChild(time);
    info.appendChild(location);

    const actions = document.createElement('div');
    actions.className = 'msg-actions';
    actions.appendChild(createLikeButton(message));
    actions.appendChild(createReplyButton(message));
    actions.appendChild(createDeleteButton());

    meta.appendChild(info);
    meta.appendChild(actions);

    li.appendChild(content);
    li.appendChild(meta);
    li.appendChild(createCommentSection(message));
    return li;
}

function createLikeButton(message) {
    const liked = Boolean(message.liked);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = `btn-like${liked ? ' liked' : ''}`;
    button.dataset.action = 'like';
    button.title = liked ? '取消点赞' : '点赞';
    button.setAttribute('aria-pressed', liked ? 'true' : 'false');

    const icon = document.createElement('span');
    icon.className = 'like-icon';
    icon.setAttribute('aria-hidden', 'true');
    icon.textContent = liked ? '❤️' : '🤍';

    const count = document.createElement('span');
    count.className = 'like-count';
    count.textContent = String(message.likes || 0);

    button.appendChild(icon);
    button.appendChild(count);
    return button;
}

function createReplyButton(message) {
    const count = Array.isArray(message.comments) ? message.comments.length : 0;
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn-reply';
    button.dataset.action = 'reply';
    button.textContent = count > 0 ? `💬 回复 ${count}` : '💬 回复';
    return button;
}

function createDeleteButton() {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'btn-delete';
    button.dataset.action = 'delete';
    button.textContent = '删除';
    return button;
}

function createCommentSection(message) {
    const section = document.createElement('div');
    section.className = 'comment-section';

    const comments = Array.isArray(message.comments) ? message.comments : [];
    if (comments.length > 0) {
        const list = document.createElement('ul');
        list.className = 'comment-list';
        comments.forEach((comment) => {
            list.appendChild(createCommentItem(comment));
        });
        section.appendChild(list);
    }

    section.appendChild(createCommentEditor(message.id));
    return section;
}

function createCommentItem(comment) {
    const li = document.createElement('li');
    li.className = 'comment-item';
    li.dataset.commentId = String(comment.id);

    const content = document.createElement('p');
    content.className = 'comment-content';
    content.textContent = comment.content;

    const meta = document.createElement('div');
    meta.className = 'comment-meta';

    const time = document.createElement('span');
    time.textContent = comment.time;

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'comment-delete';
    deleteBtn.dataset.action = 'delete-comment';
    deleteBtn.textContent = '删除';

    meta.appendChild(time);
    meta.appendChild(deleteBtn);

    li.appendChild(content);
    li.appendChild(meta);
    return li;
}

function createCommentEditor(messageId) {
    const form = document.createElement('form');
    form.className = 'comment-editor';
    form.dataset.messageId = String(messageId);
    form.hidden = !openEditors.has(messageId);

    const input = document.createElement('input');
    input.type = 'text';
    input.className = 'comment-input';
    input.maxLength = 200;
    input.autocomplete = 'off';
    input.placeholder = '回复这条留言...';
    input.value = drafts.get(messageId) || '';
    input.addEventListener('input', () => {
        if (input.value) {
            drafts.set(messageId, input.value);
        } else {
            drafts.delete(messageId);
        }
    });

    const submitBtn = document.createElement('button');
    submitBtn.type = 'submit';
    submitBtn.className = 'btn-primary btn-small';
    submitBtn.textContent = '发送';

    const cancelBtn = document.createElement('button');
    cancelBtn.type = 'button';
    cancelBtn.className = 'btn-ghost btn-small';
    cancelBtn.dataset.action = 'cancel-reply';
    cancelBtn.textContent = '取消';

    form.appendChild(input);
    form.appendChild(submitBtn);
    form.appendChild(cancelBtn);

    form.addEventListener('submit', (event) => {
        event.preventDefault();
        submitComment(messageId, input.value);
    });

    return form;
}

/* ------------------------------------------------------------------ */
/* 数据加载                                                            */
/* ------------------------------------------------------------------ */

function updateSyncTip(text) {
    if (text) {
        syncTip.textContent = text;
        return;
    }
    const now = new Date();
    syncTip.textContent = `已同步 ${now.toLocaleTimeString('zh-CN', { hour12: false })}`;
}

async function loadMessages({ silent = false } = {}) {
    try {
        const query = new URLSearchParams({ client_id: clientId });
        const response = await fetch(`/api/messages?${query.toString()}`, {
            headers: { Accept: 'application/json' },
        });
        if (!response.ok) {
            throw new Error(`HTTP ${response.status}`);
        }
        const data = await response.json();
        const payload = JSON.stringify(data);

        if (payload !== lastPayload) {
            lastPayload = payload;
            msgData = data;
            renderMessages();
        }
        updateSyncTip();
    } catch (error) {
        console.error('加载留言失败', error);
        if (!silent) {
            msgList.replaceChildren(createNotice(`加载留言失败：${error.message}`, 'error-state'));
        }
        updateSyncTip('同步失败');
    }
}

/* ------------------------------------------------------------------ */
/* 交互动作                                                            */
/* ------------------------------------------------------------------ */

function findCard(messageId) {
    return msgList.querySelector(`.message-card[data-id="${messageId}"]`);
}

function toggleEditor(card, messageId) {
    if (openEditors.has(messageId)) {
        closeEditor(card, messageId);
        return;
    }
    openEditors.add(messageId);
    const editor = card.querySelector('.comment-editor');
    if (!editor) return;
    editor.hidden = false;
    const input = editor.querySelector('.comment-input');
    if (input) input.focus();
}

function closeEditor(card, messageId) {
    openEditors.delete(messageId);
    drafts.delete(messageId);
    const editor = card.querySelector('.comment-editor');
    if (!editor) return;
    editor.hidden = true;
    const input = editor.querySelector('.comment-input');
    if (input) input.value = '';
}

async function submitComment(messageId, rawContent) {
    const content = rawContent.trim();
    if (!content) {
        alert('回复内容不能为空哦~');
        return;
    }

    const card = findCard(messageId);
    const form = card ? card.querySelector('.comment-editor') : null;
    const submitBtn = form ? form.querySelector('button[type="submit"]') : null;
    if (submitBtn) submitBtn.disabled = true;

    try {
        const response = await fetch(`/api/messages/${messageId}/comments`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `HTTP ${response.status}`);
        }
        openEditors.delete(messageId);
        drafts.delete(messageId);
        await loadMessages({ silent: true });
    } catch (error) {
        alert(`回复失败：${error.message}`);
    } finally {
        if (submitBtn) submitBtn.disabled = false;
    }
}

function updateLikeButton(button, liked, likes) {
    button.classList.toggle('liked', liked);
    button.setAttribute('aria-pressed', liked ? 'true' : 'false');
    button.title = liked ? '取消点赞' : '点赞';
    const icon = button.querySelector('.like-icon');
    const count = button.querySelector('.like-count');
    if (icon) icon.textContent = liked ? '❤️' : '🤍';
    if (count) count.textContent = String(likes);

    button.classList.remove('pop');
    // 强制重排，让连续点赞也能重新触发动画。
    void button.offsetWidth;
    button.classList.add('pop');
}

async function toggleLike(messageId, button) {
    if (button.disabled) return;
    button.disabled = true;

    try {
        const response = await fetch(`/api/messages/${messageId}/like`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ client_id: clientId }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `HTTP ${response.status}`);
        }

        const message = msgData.find((item) => item.id === messageId);
        if (message) {
            message.likes = data.likes;
            message.liked = data.liked;
        }
        // 本地状态已更新，避免下一轮轮询重复渲染。
        lastPayload = JSON.stringify(msgData);
        updateLikeButton(button, data.liked, data.likes);
    } catch (error) {
        alert(`点赞失败：${error.message}`);
    } finally {
        button.disabled = false;
    }
}

async function deleteMessage(messageId) {
    if (!window.confirm('确定要删除这条树洞吗？它下面的回复和点赞也会一起消失。')) {
        return;
    }
    try {
        const response = await fetch(`/api/messages/${messageId}`, { method: 'DELETE' });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `HTTP ${response.status}`);
        }
        await loadMessages({ silent: true });
    } catch (error) {
        alert(`删除失败：${error.message}`);
    }
}

async function deleteComment(commentId) {
    if (!window.confirm('确定要删除这条回复吗？')) {
        return;
    }
    try {
        const response = await fetch(`/api/comments/${commentId}`, { method: 'DELETE' });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `HTTP ${response.status}`);
        }
        await loadMessages({ silent: true });
    } catch (error) {
        alert(`删除回复失败：${error.message}`);
    }
}

/* ------------------------------------------------------------------ */
/* 事件绑定                                                            */
/* ------------------------------------------------------------------ */

msgList.addEventListener('click', (event) => {
    const target = event.target.closest('button[data-action]');
    if (!target) return;

    const card = target.closest('.message-card');
    if (!card) return;

    const messageId = Number(card.dataset.id);
    const action = target.dataset.action;

    switch (action) {
        case 'like':
            toggleLike(messageId, target);
            break;
        case 'reply':
            toggleEditor(card, messageId);
            break;
        case 'delete':
            deleteMessage(messageId);
            break;
        case 'cancel-reply':
            closeEditor(card, messageId);
            break;
        case 'delete-comment': {
            const item = target.closest('.comment-item');
            if (item) deleteComment(Number(item.dataset.commentId));
            break;
        }
        default:
            break;
    }
});

function updateCharCount() {
    // 用 Array.from 按码点计数，和后端 len(str) 的口径保持一致。
    const length = Array.from(msgInput.value).length;
    charCount.textContent = `${length}/200`;
    charCount.classList.toggle('limit-reached', length >= 200);
}

msgInput.addEventListener('input', updateCharCount);

msgInput.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        sendBtn.click();
    }
});

sendBtn.addEventListener('click', async () => {
    const content = msgInput.value.trim();
    if (!content) {
        alert('请输入内容后再发送哦~');
        msgInput.focus();
        return;
    }
    if (sendBtn.disabled) return;

    sendBtn.disabled = true;
    try {
        const response = await fetch('/api/messages', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content }),
        });
        const data = await response.json().catch(() => ({}));
        if (!response.ok) {
            throw new Error(data.error || `HTTP ${response.status}`);
        }
        msgInput.value = '';
        updateCharCount();
        await loadMessages({ silent: true });
        msgInput.focus();
    } catch (error) {
        alert(`发送失败：${error.message}`);
    } finally {
        sendBtn.disabled = false;
    }
});

refreshBtn.addEventListener('click', async () => {
    refreshBtn.disabled = true;
    try {
        await loadMessages();
    } finally {
        refreshBtn.disabled = false;
    }
});

/* ------------------------------------------------------------------ */
/* 轮询与其他浏览器行为                                                */
/* ------------------------------------------------------------------ */

const POLL_INTERVAL_MS = 15000;

setInterval(() => {
    if (document.hidden) return;
    const active = document.activeElement;
    // 用户正在输入时不要刷新，避免抢走焦点。
    if (active && (active.tagName === 'TEXTAREA' || active.tagName === 'INPUT')) {
        return;
    }
    loadMessages({ silent: true });
}, POLL_INTERVAL_MS);

document.addEventListener('visibilitychange', () => {
    if (!document.hidden) {
        loadMessages({ silent: true });
    }
});

/* 初始化 */
updateCharCount();
loadMessages();
