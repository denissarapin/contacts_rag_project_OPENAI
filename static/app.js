(function () {
  const phoneDigitsRegex = /^[0-9]+$/;

  function markInvalid(input, message) {
    input.classList.add("is-invalid");
    input.classList.remove("is-valid");
    const mb3 = input.closest(".mb-3");
    const feedback = mb3 ? mb3.querySelector(".invalid-feedback") : null;
    if (feedback && message) feedback.textContent = message;
  }

  function markValid(input) {
    input.classList.remove("is-invalid");
    input.classList.add("is-valid");
  }

  document.addEventListener("submit", function (event) {
    const form = event.target;
    if (!form.classList.contains("needs-validation")) return;

    const emailInput = form.querySelector('input[type="email"]');
    const phoneInput = form.querySelector('input[name="phone_number"]');

    let isOk = true;

    if (emailInput) {
      if (!emailInput.value || !emailInput.checkValidity()) {
        markInvalid(emailInput, "Invalid email address.");
        isOk = false;
      } else {
        markValid(emailInput);
      }
    }

    if (phoneInput) {
      const phoneValue = (phoneInput.value || "").trim();
      
      if (!phoneValue) {
        markInvalid(phoneInput, "Phone number is required.");
        isOk = false;
      } else {
        const digitsOnly = phoneValue.replace(/\D/g, "");
        if (!phoneDigitsRegex.test(digitsOnly)) {
          markInvalid(phoneInput, "Phone number must contain only digits.");
          isOk = false;
        } else if (digitsOnly.length !== 9) {
          markInvalid(phoneInput, "Phone number must be exactly 9 digits.");
          isOk = false;
        } else {
          markValid(phoneInput);
        }
      }
    }

    if (!isOk) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
})();

function initContactsChat() {
  const chatBox = document.getElementById("chatBox");
  const chatToggleBtn = document.getElementById("chatToggleBtn");
  const chatCloseBtn = document.getElementById("chatCloseBtn");
  const chatNewBtn = document.getElementById("chatNewBtn");
  const chatMessages = document.getElementById("chatMessages");
  const chatInput = document.getElementById("chatInput");
  const chatSendBtn = document.getElementById("chatSendBtn");

  if (!chatBox || !chatToggleBtn || !chatCloseBtn || !chatNewBtn || !chatMessages || !chatInput || !chatSendBtn) {
    return;
  }

  const DEFAULT_BOT_GREETING = "Hi! I'm your AI assistant. How can I help you?";

  let currentAbortController = null;
  let currentStreamReader = null;

  function getCsrfToken() {
    const m = document.querySelector('meta[name="csrf-token"]');
    return m ? m.getAttribute("content") || "" : "";
  }

  function clearMessagesDom() {
    chatMessages.innerHTML = "";
  }

  function renderDefaultGreeting() {
    clearMessagesDom();
    addMessage(DEFAULT_BOT_GREETING, "bot");
  }

  function renderHistoryMessages(messages) {
    clearMessagesDom();
    if (!messages || !messages.length) {
      renderDefaultGreeting();
      return;
    }
    for (let i = 0; i < messages.length; i++) {
      const m = messages[i];
      const role = m.role;
      const content = typeof m.content === "string" ? m.content : "";
      if (role === "user") {
        addMessage(content, "user");
      } else if (role === "assistant" && content) {
        const el = addMessage("", "bot");
        el.innerHTML = formatBotMarkdown(content);
      }
    }
  }

  function loadChatHistoryFromServer() {
    fetch("/api/chat/history/", { credentials: "same-origin" })
      .then(function (res) {
        if (!res.ok) throw new Error("history " + res.status);
        return res.json();
      })
      .then(function (data) {
        const list = data && Array.isArray(data.messages) ? data.messages : [];
        renderHistoryMessages(list);
      })
      .catch(function () {
        renderDefaultGreeting();
      });
  }

  function startNewChatSession() {
    closeCurrentStream();
    setChatLoading(true);
    chatNewBtn.disabled = true;
    fetch("/api/chat/new/", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "X-CSRFToken": getCsrfToken(),
        "Content-Type": "application/json",
      },
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) throw new Error("new " + res.status);
        return res.json();
      })
      .then(function () {
        renderDefaultGreeting();
        chatInput.focus();
      })
      .catch(function () {
        renderDefaultGreeting();
      })
      .finally(function () {
        setChatLoading(false);
        chatNewBtn.disabled = false;
      });
  }

  function escapeHtml(s) {
    const d = document.createElement("div");
    d.textContent = s;
    return d.innerHTML;
  }

  function formatBotMarkdown(text) {
    let h = escapeHtml(text);
    h = h.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    h = h.replace(/\n/g, "<br>");
    return '<div class="chat-md">' + h + "</div>";
  }

  function addMessage(text, sender) {
    const messageDiv = document.createElement("div");
    messageDiv.classList.add("chat-message", sender);
    if (sender === "user") {
      messageDiv.textContent = text;
    } else if (text) {
      messageDiv.innerHTML = formatBotMarkdown(text);
    }
    chatMessages.appendChild(messageDiv);
    chatMessages.scrollTop = chatMessages.scrollHeight;
    return messageDiv;
  }

  function setBotStreaming(el, streaming) {
    if (!el) return;
    el.classList.toggle("is-streaming", streaming);
  }

  function setChatLoading(isLoading) {
    chatSendBtn.disabled = isLoading;
  }

  function closeCurrentStream() {
    if (currentAbortController) {
      currentAbortController.abort();
      currentAbortController = null;
    }
    if (currentStreamReader) {
      currentStreamReader.cancel().catch(function () {});
      currentStreamReader = null;
    }
  }

  async function streamBotReply(message, onChunk) {
    const abortController = new AbortController();
    currentAbortController = abortController;

    const response = await fetch("/api/chat/stream/", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "X-CSRFToken": getCsrfToken(),
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ message: message }),
      signal: abortController.signal,
    });

    if (!response.ok) {
      let errorMessage = "Error receiving response.";
      try {
        const data = await response.json();
        if (data && typeof data.error === "string" && data.error.trim()) {
          errorMessage = data.error;
        }
      } catch (_) {}
      throw new Error(errorMessage);
    }

    if (!response.body) {
      throw new Error("Empty response stream.");
    }

    const decoder = new TextDecoder();
    const reader = response.body.getReader();
    currentStreamReader = reader;
    try {
      while (true) {
        const result = await reader.read();
        if (result.done) break;
        onChunk(decoder.decode(result.value, { stream: true }));
      }
      const tail = decoder.decode();
      if (tail) onChunk(tail);
    } finally {
      currentStreamReader = null;
      currentAbortController = null;
    }
  }

  async function sendMessage() {
    const message = chatInput.value.trim();
    if (!message) return;

    closeCurrentStream();

    addMessage(message, "user");
    chatInput.value = "";
    setChatLoading(true);

    const botMessageDiv = addMessage("", "bot");
    setBotStreaming(botMessageDiv, true);

    let botBuffer = "";
    try {
      await streamBotReply(message, function (chunk) {
        botBuffer += chunk;
        botMessageDiv.innerHTML = formatBotMarkdown(botBuffer);
        chatMessages.scrollTop = chatMessages.scrollHeight;
      });
    } catch (error) {
      if (!botBuffer.trim()) {
        const messageText = error && error.message ? error.message : "Error receiving response.";
        botMessageDiv.textContent = messageText;
      } else {
        botMessageDiv.innerHTML = formatBotMarkdown(botBuffer);
      }
    } finally {
      setBotStreaming(botMessageDiv, false);
      setChatLoading(false);
      chatInput.focus();
    }
  }

  chatToggleBtn.addEventListener("click", function () {
    chatBox.classList.add("is-chat-open");
    chatToggleBtn.classList.add("is-hidden");
    chatInput.focus();
  });

  chatCloseBtn.addEventListener("click", function () {
    chatBox.classList.remove("is-chat-open");
    chatToggleBtn.classList.remove("is-hidden");
  });

  chatNewBtn.addEventListener("click", function () {
    startNewChatSession();
  });

  chatSendBtn.addEventListener("click", sendMessage);

  chatInput.addEventListener("keydown", function (event) {
    if (event.key === "Enter" && !chatSendBtn.disabled) {
      sendMessage();
    }
  });

  window.addEventListener("beforeunload", function () {
    closeCurrentStream();
  });

  loadChatHistoryFromServer();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initContactsChat);
} else {
  initContactsChat();
}
