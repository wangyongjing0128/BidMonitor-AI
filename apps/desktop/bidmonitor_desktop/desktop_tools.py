"""History browsing and explainable keyword rules for the original desktop app."""
import queue
import sqlite3
import threading
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
from .history import History  # 兼容旧导入；实现位于无 Tkinter 依赖的 history.py。
from .matcher.keyword import KeywordMatcher


def explain(include, exclude, must, title, content):
    split = lambda text: [w.strip() for w in text.replace('，', ',').split(',') if w.strip()]
    matcher = KeywordMatcher(split(include), split(exclude), split(must))
    text = '\n'.join([title, content]).lower()
    hits = lambda words: '、'.join(w for w in words if w in text) or '无'
    return '\n'.join([
        '关键词规则结果：' + ('符合' if matcher.match_any(title, content).matched else '不符合'),
        '关注词命中：' + hits(matcher.include_keywords),
        '必须包含组命中：' + (hits(matcher.must_contain_keywords) if matcher.must_contain_keywords else '未设置'),
        '排除词命中：' + hits(matcher.exclude_keywords),
        '逻辑：关注词任一命中 AND 必须组任一命中（若设置）AND 无排除词。标题与正文合并判断。',
        '仅预览关键词规则，不调用 AI、不发送通知；正式 AI 判断可能进一步排除。'])


def show_history(gui):
    win = tk.Toplevel(gui.root)
    win.title('历史结果 · 查询与导出')
    screen_width = win.winfo_screenwidth()
    screen_height = win.winfo_screenheight()
    if type(screen_width) is int and type(screen_height) is int:
        width = min(1180, max(900, screen_width - 40))
        height = min(760, max(620, screen_height - 80))
        win.geometry(f'{width}x{height}')
    else:
        win.geometry('1100x620')
    history, variables, offset = gui.application, {}, [0]
    try:
        sources = history.history_sources()
        review_status = history.ai_review_status()
    except (ValueError, sqlite3.Error, RuntimeError) as error:
        messagebox.showerror('历史结果不可用', str(error), parent=win)
        win.destroy()
        return
    fields = ttk.Frame(win, padding=10)
    fields.pack(fill='x')
    definitions = [
        ('keyword', '关键词（空格表示同时匹配）', 24),
        ('source', '来源', 18),
        ('notified', '通知状态', 16),
        ('ai_state', 'AI 判定', 18),
        ('start', '发布起始 YYYY-MM-DD', 18),
        ('end', '发布截止 YYYY-MM-DD', 18),
    ]
    for index, (key, label, width) in enumerate(definitions):
        box = ttk.Frame(fields)
        box.grid(row=index // 3, column=index % 3, padx=4, pady=3, sticky='ew')
        ttk.Label(box, text=label).pack(anchor='w')
        variables[key] = tk.StringVar()
        if key in ('source', 'notified', 'ai_state'):
            if key == 'source':
                values = ['全部来源'] + sources
            elif key == 'notified':
                values = ['全部状态', '待通知/失败', '已有提交或送达']
            else:
                values = ['全部 AI 状态', 'AI 相关公告', '已筛除公告', '待复核公告', '无 AI 判定']
            variables[key].set(values[0])
            widget = ttk.Combobox(
                box, textvariable=variables[key], values=values,
                state='readonly', width=width)
        else:
            widget = ttk.Entry(box, textvariable=variables[key], width=width)
        widget.pack(fill='x')
    for column in range(3):
        fields.columnconfigure(column, weight=1)

    toolbar = ttk.Frame(win, padding=(10, 3))
    toolbar.pack(fill='x')
    review_bar = ttk.Frame(win, padding=(10, 3))
    review_bar.pack(fill='x')
    status = tk.StringVar()
    ttk.Label(win, textvariable=status, padding=(10, 4)).pack(fill='x')
    detail = scrolledtext.ScrolledText(win, height=5, state='disabled', wrap='word')
    detail.pack(fill='x', padx=10, pady=(2, 6))
    frame = ttk.Frame(win, padding=10)
    frame.pack(fill='both', expand=True)
    columns = (
        'title', 'publish_date', 'source', 'purchaser', 'ai_state',
        'ai_reason', 'notified', 'url',
    )
    tree = ttk.Treeview(frame, columns=columns, show='headings', selectmode='browse')
    for key, label, width in zip(
            columns,
            ['标题', '发布日期', '来源', '采购单位', 'AI 判定', 'AI 理由 / 待复核原因',
             '通知状态', '原文链接'],
            [260, 100, 130, 120, 110, 300, 140, 260]):
        tree.heading(key, text=label)
        tree.column(key, width=width, minwidth=70)
    vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
    horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
    tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    tree.grid(row=0, column=0, sticky='nsew')
    vertical.grid(row=0, column=1, sticky='ns')
    horizontal.grid(row=1, column=0, sticky='ew')
    frame.rowconfigure(0, weight=1)
    frame.columnconfigure(0, weight=1)
    active = [{}]
    current_rows = {}
    review_queue = queue.Queue()
    busy = [False]

    def filters():
        values = {key: var.get().strip() for key, var in variables.items()}
        if values['source'] == '全部来源':
            values['source'] = ''
        values['notified'] = {
            '全部状态': '', '待通知/失败': '0', '已有提交或送达': '1',
        }[values['notified']]
        values['ai_state'] = {
            '全部 AI 状态': '', 'AI 相关公告': 'relevant', '已筛除公告': 'rejected',
            '待复核公告': 'pending', '无 AI 判定': 'none',
        }[values['ai_state']]
        return values

    def selected_row():
        selection = tree.selection()
        return current_rows.get(selection[0]) if selection else None

    def show_detail(event=None):
        row = selected_row()
        detail.configure(state='normal')
        detail.delete('1.0', 'end')
        if row:
            retry = row['ai_next_retry_at'] or '无自动重试；可在本页显式重试'
            detail.insert('1.0', '\n'.join([
                f"公告：{row['title']}",
                f"AI 判定：{row['ai_state_label']}；原因：{row['ai_reason'] or '无'}",
                f"复核轮次：{row['ai_attempt_count']}；下次复核：{retry}",
                f"人工纠正理由：{row['ai_correction_reason'] or '无'}；"
                f"通知：{row['notification_state_label']}",
            ]))
        detail.configure(state='disabled')
        correction.configure(
            state='normal' if row and row['ai_state'] == 'rejected' and not busy[0]
            else 'disabled')
        retry_button.configure(
            state='normal' if not busy[0] and (
                not row or row['ai_state'] == 'pending') else 'disabled')

    def load(reset=False):
        try:
            values = filters()
            position = 0 if reset else offset[0]
            total, rows = history.query_history(**values, offset=position)
            if position >= total and position:
                position = max(0, ((total - 1) // 100) * 100)
                total, rows = history.query_history(**values, offset=position)
            offset[0], active[0] = position, values
            for item in tree.get_children():
                tree.delete(item)
            current_rows.clear()
            for row in rows:
                item = tree.insert('', 'end', values=[
                    row['title'], row['publish_date'] or '未知', row['source'],
                    row['purchaser'], row['ai_state_label'], row['ai_reason'],
                    row['notification_state_label'], row['url'],
                ])
                current_rows[item] = row
            recovery = ('；过去从未入库的筛除公告无法恢复' if
                        review_status['legacy_pending_count'] or
                        review_status['migration_required'] else '')
            status.set(
                f'共 {total} 条 · 第 {position // 100 + 1 if total else 0}/'
                f'{(total + 99) // 100} 页 · 每页100条；已筛除默认不通知，'
                f'待复核最多自动重试 {review_status["max_automatic_attempts"]} 轮'
                f'（间隔 {review_status["retry_delay_seconds"]} 秒）{recovery}。')
            previous.configure(state='normal' if position else 'disabled')
            following.configure(state='normal' if position + 100 < total else 'disabled')
            show_detail()
        except (ValueError, sqlite3.Error, RuntimeError) as error:
            messagebox.showerror('查询失败', str(error), parent=win)

    def page(delta):
        if filters() != active[0]:
            load(True)
            return
        offset[0] = max(0, offset[0] + delta)
        load()

    def export():
        try:
            values = filters()
            history.query_history(**values, limit=1)
            path = filedialog.asksaveasfilename(
                parent=win, title='导出全部符合条件的结果', defaultextension='.csv',
                filetypes=[('CSV文件', '*.csv')])
            if path:
                count = history.export_history(path, **values)
                messagebox.showinfo(
                    '导出完成', f'已导出 {count} 条符合当前条件的记录。', parent=win)
        except (ValueError, sqlite3.Error, OSError, RuntimeError) as error:
            messagebox.showerror('导出失败', str(error), parent=win)

    def open_link(event=None):
        row = selected_row()
        if row and row['url'].startswith(('https://', 'http://')):
            webbrowser.open(row['url'])

    def finish_review(action):
        try:
            kind, result, error = review_queue.get_nowait()
        except queue.Empty:
            if win.winfo_exists():
                win.after(50, lambda: finish_review(action))
            return
        busy[0] = False
        stop_review.configure(state='disabled')
        if error is not None:
            safe = history.redact_sensitive(str(error))
            gui.log(f'AI 复核操作失败：{safe}')
            messagebox.showerror('AI 复核操作失败', safe, parent=win)
        elif kind == 'correct':
            gui.log(f"AI 判定纠正完成：{result['url']}；通知请求 {result['notification_request_count']} 次")
        else:
            gui.log(
                f"待复核复核完成：尝试 {result['attempted']} 条，相关 {result['relevant']} 条，"
                f"筛除 {result['rejected']} 条，仍待复核 {result['pending']} 条")
        load(True)

    def start_review(kind, operation):
        if busy[0]:
            return
        busy[0] = True
        correction.configure(state='disabled')
        retry_button.configure(state='disabled')
        stop_review.configure(state='normal')
        status.set('正在执行 AI 复核操作；可点击“停止复核”中断后续请求。')

        def worker():
            try:
                result = operation()
            except Exception as error:
                review_queue.put((kind, None, error))
            else:
                review_queue.put((kind, result, None))

        threading.Thread(target=worker, daemon=True, name='BidMonitorAIReview').start()
        win.after(50, lambda: finish_review(operation))

    def correct():
        row = selected_row()
        if not row or row['ai_state'] != 'rejected':
            return
        if not messagebox.askyesno(
                '纠正 AI 筛除判定',
                '将选中公告改为 AI 相关公告，保留原筛除理由。\n'
                '后续通知遵循当前开关和既有账本；已提交或已送达目标不会重复发送。\n\n是否继续？',
                parent=win):
            return
        start_review('correct', lambda: history.correct_ai_rejection(row['url']))

    def retry():
        row = selected_row()
        urls = [row['url']] if row and row['ai_state'] == 'pending' else None
        start_review('retry', lambda: history.retry_ai_pending(urls=urls))

    ttk.Button(toolbar, text='查询 / 刷新', command=lambda: load(True)).pack(side='left')
    ttk.Button(toolbar, text='导出全部符合条件的结果', command=export).pack(side='left', padx=6)
    ttk.Button(toolbar, text='打开选中公告原文', command=open_link).pack(side='left')
    previous = ttk.Button(toolbar, text='上一页', command=lambda: page(-100))
    previous.pack(side='right')
    following = ttk.Button(toolbar, text='下一页', command=lambda: page(100))
    following.pack(side='right', padx=6)
    correction = ttk.Button(review_bar, text='纠正选中为 AI 相关', command=correct)
    correction.pack(side='left')
    retry_button = ttk.Button(review_bar, text='立即重试待复核', command=retry)
    retry_button.pack(side='left', padx=6)
    stop_review = ttk.Button(
        review_bar, text='停止复核', command=history.stop, state='disabled')
    stop_review.pack(side='left')
    ttk.Label(
        review_bar,
        text='筛除理由保留；待复核有界退避；通知只看当前开关与既有账本。',
    ).pack(side='left', padx=8)
    tree.bind('<Double-1>', open_link)
    tree.bind('<<TreeviewSelect>>', show_detail)
    win.bind('<Return>', lambda event: load(True))
    load(True)
    return win

def show_rules(gui):
    win = tk.Toplevel(gui.root)
    win.title('规则预览 · 不调用 AI')
    win.geometry('800x650')
    frame = ttk.Frame(win,padding=15)
    frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='使用主界面当前规则；关注词为空时沿用原版默认值。预览不会保存设置或开始采集。').pack(anchor='w')
    ttk.Label(frame,text='公告标题').pack(anchor='w',pady=(12,0))
    title = ttk.Entry(frame)
    title.pack(fill='x')
    ttk.Label(frame,text='公告正文（可选）').pack(anchor='w',pady=(10,0))
    content = scrolledtext.ScrolledText(frame,height=8)
    content.pack(fill='both',expand=True)
    result = scrolledtext.ScrolledText(frame,height=10,state='disabled')
    result.pack(fill='both',expand=True,pady=10)
    def preview():
        include = gui.keywords_var.get().strip() or gui.DEFAULT_KEYWORDS
        message = explain(include,gui.exclude_var.get(),gui.must_contain_var.get(),title.get(),content.get('1.0','end-1c'))
        result.configure(state='normal')
        result.delete('1.0','end')
        result.insert('1.0',message)
        result.configure(state='disabled')
    ttk.Button(frame,text='预览匹配结果',command=preview).pack()
