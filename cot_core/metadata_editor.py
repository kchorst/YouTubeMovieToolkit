"""Modal, multiline editor for existing live YouTube metadata.

Returns None on cancel/close; never writes to YouTube itself.
"""


def edit_live_metadata(title, description, tags, ai_rewrite=None):
    import tkinter as tk
    from tkinter import ttk, messagebox

    root = tk.Tk()
    root.title('Edit Live YouTube Metadata')
    root.geometry('900x680')
    root.minsize(600, 460)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(3, weight=1)
    result = [None]

    ttk.Label(root, text='Title (100 characters maximum)').grid(row=0, column=0, sticky='w', padx=14, pady=(12, 2))
    title_var = tk.StringVar(value=title or '')
    title_entry = ttk.Entry(root, textvariable=title_var)
    title_entry.grid(row=1, column=0, sticky='ew', padx=14)
    ttk.Label(root, text='Description (5000 characters maximum; multiple lines supported)').grid(row=2, column=0, sticky='w', padx=14, pady=(12, 2))
    desc_box = tk.Text(root, wrap='word', undo=True)
    desc_box.grid(row=3, column=0, sticky='nsew', padx=14)
    desc_box.insert('1.0', description or '')
    ttk.Label(root, text='Tags (comma separated)').grid(row=4, column=0, sticky='w', padx=14, pady=(12, 2))
    tags_box = tk.Text(root, height=3, wrap='word', undo=True)
    tags_box.grid(row=5, column=0, sticky='ew', padx=14)
    tags_box.insert('1.0', ', '.join(tags) if isinstance(tags, (list, tuple)) else (tags or ''))

    buttons = ttk.Frame(root)
    buttons.grid(row=6, column=0, sticky='e', padx=14, pady=14)

    def save():
        new_title = title_var.get().strip()
        new_desc = desc_box.get('1.0', 'end-1c')
        new_tags = tags_box.get('1.0', 'end-1c').strip()
        if not new_title:
            messagebox.showerror('Invalid title', 'Title cannot be empty.', parent=root)
            return
        if len(new_title) > 100 or len(new_desc) > 5000:
            messagebox.showerror('Metadata too long', 'Title limit: 100 characters; description limit: 5000.', parent=root)
            return
        result[0] = (new_title, new_desc, new_tags)
        root.destroy()

    if ai_rewrite is not None:
        import threading
        import queue
        responses = queue.Queue()
        busy = [False]
        closed = [False]

        def poll():
            if closed[0]:
                return
            try:
                success, data = responses.get_nowait()
            except queue.Empty:
                root.after(100, poll)
                return
            busy[0] = False
            ai_button.configure(state='normal')
            if not success:
                messagebox.showerror('Local LLM', str(data), parent=root)
                return
            if not messagebox.askyesno('Apply AI suggestion?',
                    'Replace the fields with the AI suggestion? You can review and edit before saving.', parent=root):
                return
            proposed_title, proposed_desc, proposed_tags = data
            title_var.set(proposed_title)
            desc_box.delete('1.0', 'end')
            desc_box.insert('1.0', proposed_desc)
            tags_box.delete('1.0', 'end')
            tags_box.insert('1.0', proposed_tags)

        def request_ai():
            if busy[0]:
                return
            current = (title_var.get(), desc_box.get('1.0', 'end-1c'),
                       tags_box.get('1.0', 'end-1c'))
            busy[0] = True
            ai_button.configure(state='disabled')
            def worker():
                try:
                    responses.put((True, ai_rewrite(*current)))
                except Exception as exc:
                    responses.put((False, exc))
            threading.Thread(target=worker, daemon=True).start()
            root.after(100, poll)

        ai_button = ttk.Button(buttons, text='AI Rewrite', command=request_ai)
        ai_button.pack(side='left', padx=(0, 16))

        def close_editor():
            closed[0] = True
            root.destroy()
    else:
        close_editor = root.destroy

    ttk.Button(buttons, text='Cancel', command=close_editor).pack(side='right', padx=(8, 0))
    ttk.Button(buttons, text='Use These Edits', command=save).pack(side='right')
    root.protocol('WM_DELETE_WINDOW', close_editor)
    title_entry.focus_set()
    root.mainloop()
    return result[0]
