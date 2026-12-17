import { useEffect, useRef, useState, useContext } from 'react';
import type { CopilotChatViewProps } from '@copilotkit/react-core/v2';
import Markdown from 'react-markdown';
import {
  ArrowUpOutlined,
  PlusOutlined,
  CloseOutlined,
  ThunderboltOutlined,
  LinkOutlined,
  TeamOutlined,
  FormOutlined,
} from '@ant-design/icons';
import { useSession, ConversationSettings } from './context';

export function Conversation({
  messages = [],
  isRunning,
  onStop,
  onSubmitMessage,
  isConnecting,
}: CopilotChatViewProps) {
  const { thread, drafts, select, sent, reference, setReference, openPicker, openTeam, refresh } = useSession();
  const { tool: Tool, suggestions, error, prepare } = useContext(ConversationSettings)!;
  const [text, setText] = useState(() => drafts.get(thread) || '');
  const scroll = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLTextAreaElement>(null);
  const running = useRef(false),
    follow = useRef(true);
  useEffect(() => {
    if (running.current && !isRunning) refresh();
    running.current = !!isRunning;
  }, [isRunning, refresh]);
  const tail = messages.at(-1)?.content;
  useEffect(() => {
    if (follow.current && scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
  }, [messages, tail, isRunning]);
  function submit(value: string) {
    if (!value.trim() || isRunning || !onSubmitMessage || isConnecting) return;
    if(!prepare())return;
    follow.current = true;
    sent(value.trim());
    onSubmitMessage(value.trim());
    drafts.delete(thread);
    setText('');
  }
  const results = new Map(
    messages.flatMap((m) =>
      m.role === 'tool' ? [[m.toolCallId, typeof m.content === 'string' ? m.content : ''] as const] : []
    )
  );
  return (
    <>
      <div
        className="aw-feed"
        ref={scroll}
        onScroll={(e) => {
          const el = e.currentTarget;
          follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 50;
        }}
      >
        {!messages.length && !isConnecting && (
          <section className="aw-welcome">
            <span className="aw-spark">
              <ThunderboltOutlined />
            </span>
            <h2>今天想处理什么？</h2>
            <p>打开业务页面，或从一项团队工作开始。</p>
            <div>
              {suggestions.map((q) => (
                <button key={q} className="aw-ref" onClick={() => submit(q)}>
                  <FormOutlined />
                  {q}
                </button>
              ))}
            </div>
          </section>
        )}
        {isConnecting && !messages.length && <p className="aw-muted">正在恢复会话…</p>}
        {messages.map((m, i) => {
          if (m.role === 'user')
            return (
              <div key={m.id} className="aw-user">
                {typeof m.content === 'string' ? m.content : '用户消息'}
              </div>
            );
          if (m.role !== 'assistant') return null;
          return (
            <div key={m.id} className="aw-answer">
              {(!i || messages[i - 1].role === 'user') && (
                <strong>
                  <span className="aw-spark">
                    <ThunderboltOutlined />
                  </span>
                  前台助手 <small>Agent</small>
                </strong>
              )}
              {m.toolCalls?.map((c) => (
                <Tool key={c.id} name={c.function.name} toolCallId={c.id} result={results.get(c.id)} />
              ))}
              {typeof m.content === 'string' && m.content && (
                <Markdown skipHtml disallowedElements={['img', 'a']} unwrapDisallowed>
                  {m.content}
                </Markdown>
              )}
            </div>
          );
        })}
        {isRunning && (
          <span className="aw-muted" role="status">
            正在处理…
          </span>
        )}
        {error && <p role="alert">{error}</p>}
      </div>
      <div className="aw-input">
        <div className="aw-chips">
          {!!messages.length && suggestions.slice(0, 2).map((q) => (
            <button
              key={q}
              disabled={isRunning}
              onClick={() => {
                drafts.set(thread, q);
                setText(q);
                input.current?.focus();
              }}
            >
              {q}
            </button>
          ))}
          {openTeam && <button onClick={openTeam}>
            <TeamOutlined />
            交给团队
          </button>}
        </div>
        <div className="aw-composer">
          <textarea
            ref={input}
            value={text}
            aria-label="给前台助手发消息"
            placeholder="给前台助手发消息…"
            rows={2}
            onChange={(e) => {
              drafts.set(thread, e.target.value);
              setText(e.target.value);
            }}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.nativeEvent.isComposing && !e.shiftKey && e.keyCode !== 229) {
                e.preventDefault();
                submit(text);
              }
            }}
          />
          <div>
            <button className="aw-icon" title="打开工作区" onClick={openPicker}>
              <PlusOutlined />
            </button>
            {reference ? (
              <>
                <span className="aw-citation">
                  <LinkOutlined />
                  {reference.label}
                </span>
                <button className="aw-icon" aria-label="移除引用" onClick={() => setReference()}>
                  <CloseOutlined />
                </button>
              </>
            ) : (
              <button onClick={() => select()} className="aw-subtle" aria-label="新建对话">
                新建对话
              </button>
            )}
            <button
              className="aw-send aw-push"
              aria-label={isRunning ? '停止生成' : '发送消息'}
              disabled={!isRunning && (!text.trim() || isConnecting)}
              onClick={() => (isRunning ? onStop?.() : submit(text))}
            >
              {isRunning ? '■' : <ArrowUpOutlined />}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
