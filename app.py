import csv
import io
import math
import sqlite3
import textwrap
from contextlib import contextmanager
from datetime import date
from pathlib import Path

import streamlit as st


DB_PATH = Path(__file__).with_name("works.db")
GENRES = ("映画", "漫画", "ドラマ", "アニメ", "本", "その他")
RATING_LABELS = ("未評価", "★1", "★2", "★3", "★4", "★5")
CSV_COLUMNS = (
    "作品名",
    "よみがな",
    "ジャンル",
    "評価",
    "最後に見た日",
    "回数",
    "メモ",
    "進捗メモ",
)
GENRE_COLORS = {
    "映画": ("#edf5ff", "#9fc5f8"),
    "漫画": ("#eff8ee", "#a9d6a3"),
    "ドラマ": ("#f5f0fa", "#c5a9df"),
    "アニメ": ("#fff0f5", "#f0b0c7"),
    "本": ("#fff6e9", "#edc58b"),
    "その他": ("#f3f4f5", "#c5c9ce"),
}


@contextmanager
def database():
    """SQLite接続を開き、処理後に必ず閉じる。"""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def insert_viewing(connection, work_id, viewed_date, rating, memo):
    connection.execute(
        """
        INSERT INTO viewings (work_id, viewed_date, rating, memo)
        VALUES (?, ?, ?, ?)
        """,
        (work_id, viewed_date, rating, memo),
    )


def refresh_work_summary(connection, work_id):
    """最新の履歴を、編集タブ互換の作品情報にも反映する。"""
    latest = connection.execute(
        """
        SELECT rating, memo FROM viewings
        WHERE work_id = ?
        ORDER BY created_at DESC, id DESC
        LIMIT 1
        """,
        (work_id,),
    ).fetchone()
    latest_date = connection.execute(
        "SELECT MAX(viewed_date) FROM viewings WHERE work_id = ?",
        (work_id,),
    ).fetchone()[0]
    rating = latest["rating"] if latest else None
    memo = latest["memo"] if latest else ""
    connection.execute(
        "UPDATE works SET rating = ?, memo = ?, last_seen = ? WHERE id = ?",
        (rating, memo, latest_date, work_id),
    )


def initialize_database():
    """テーブル作成、初回サンプル登録、既存評価の一度だけの移行を行う。"""
    with database() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS works (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                reading TEXT NOT NULL DEFAULT '',
                genre TEXT NOT NULL,
                rating INTEGER,
                last_seen TEXT,
                times_seen INTEGER NOT NULL DEFAULT 1,
                memo TEXT NOT NULL DEFAULT '',
                progress TEXT NOT NULL DEFAULT '',
                UNIQUE(title, genre)
            )
            """
        )
        connection.execute(
            "CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS viewings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                work_id INTEGER NOT NULL,
                viewed_date TEXT,
                rating INTEGER,
                memo TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(work_id) REFERENCES works(id) ON DELETE CASCADE
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS viewings_work_id_idx ON viewings(work_id)"
        )

        sample_data_initialized = connection.execute(
            "SELECT value FROM settings WHERE key = 'sample_data_initialized'"
        ).fetchone()
        if sample_data_initialized is None:
            connection.executemany(
                """
                INSERT INTO works
                    (title, reading, genre, rating, last_seen, times_seen, memo, progress)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("サンプル映画", "", "映画", 4, None, 2, "感動した", ""),
                    (
                        "サンプル漫画",
                        "",
                        "漫画",
                        5,
                        None,
                        1,
                        "",
                        "12巻まで読んだ／15巻まで所持、次は16巻",
                    ),
                ],
            )
            connection.execute(
                "INSERT INTO settings (key, value) VALUES ('sample_data_initialized', '1')"
            )

        migration_done = connection.execute(
            "SELECT value FROM settings WHERE key = 'viewings_migration_done'"
        ).fetchone()
        if migration_done is None:
            viewing_count = connection.execute(
                "SELECT COUNT(*) FROM viewings"
            ).fetchone()[0]
            if viewing_count == 0:
                old_works = connection.execute(
                    "SELECT id, rating, last_seen, memo FROM works"
                ).fetchall()
                for work in old_works:
                    if (
                        work["rating"] is not None
                        or work["last_seen"]
                        or work["memo"]
                    ):
                        insert_viewing(
                            connection,
                            work["id"],
                            work["last_seen"],
                            work["rating"],
                            work["memo"] or "",
                        )
            connection.execute(
                "INSERT INTO settings (key, value) VALUES ('viewings_migration_done', '1')"
            )


def get_works():
    """作品と履歴を読み込み、一覧用の平均評価や最新メモを計算する。"""
    with database() as connection:
        works = [
            dict(row)
            for row in connection.execute("SELECT * FROM works ORDER BY id").fetchall()
        ]
        histories = connection.execute(
            """
            SELECT work_id, viewed_date, rating, memo
            FROM viewings
            ORDER BY created_at DESC, id DESC
            """
        ).fetchall()

    histories_by_work = {}
    for history in histories:
        histories_by_work.setdefault(history["work_id"], []).append(dict(history))

    for work in works:
        work_histories = histories_by_work.get(work["id"], [])
        rated = [item["rating"] for item in work_histories if item["rating"] is not None]
        work["average_rating"] = sum(rated) / len(rated) if rated else None
        latest = work_histories[0] if work_histories else None
        work["rating"] = latest["rating"] if latest else None
        work["memo"] = latest["memo"] if latest else ""
        work["latest_memo"] = work["memo"]
        viewed_dates = [
            item["viewed_date"] for item in work_histories if item["viewed_date"]
        ]
        work["last_seen"] = max(viewed_dates) if viewed_dates else None
    return works


def get_work(work_id):
    return next((work for work in get_works() if work["id"] == work_id), None)


def get_viewings(work_id):
    """日付が新しい順、日付未記入は最後になる順で履歴を返す。"""
    with database() as connection:
        return [
            dict(row)
            for row in connection.execute(
                """
                SELECT id, work_id, viewed_date, rating, memo, created_at
                FROM viewings
                WHERE work_id = ?
                ORDER BY viewed_date IS NULL, viewed_date DESC, id DESC
                """,
                (work_id,),
            ).fetchall()
        ]


def save_new_work(work):
    """追加画面の入力を作品と、入力済みなら初回履歴として保存する。"""
    with database() as connection:
        cursor = connection.execute(
            """
            INSERT INTO works
                (title, reading, genre, rating, last_seen, times_seen, memo, progress)
            VALUES
                (:title, :reading, :genre, :rating, :last_seen, :times_seen, :memo, :progress)
            """,
            work,
        )
        work_id = cursor.lastrowid
        if work["rating"] is not None or work["last_seen"] or work["memo"]:
            insert_viewing(
                connection,
                work_id,
                work["last_seen"],
                work["rating"],
                work["memo"],
            )
            refresh_work_summary(connection, work_id)


def update_work(work_id, work):
    """作品情報を更新し、評価・日付・メモは最新履歴として編集する。"""
    with database() as connection:
        connection.execute(
            """
            UPDATE works
            SET title = :title, reading = :reading, genre = :genre,
                times_seen = :times_seen, progress = :progress
            WHERE id = :id
            """,
            {**work, "id": work_id},
        )
        latest = connection.execute(
            """
            SELECT id FROM viewings
            WHERE work_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (work_id,),
        ).fetchone()
        if latest:
            connection.execute(
                """
                UPDATE viewings SET viewed_date = ?, rating = ?, memo = ?
                WHERE id = ?
                """,
                (work["last_seen"], work["rating"], work["memo"], latest["id"]),
            )
        elif work["rating"] is not None or work["last_seen"] or work["memo"]:
            insert_viewing(
                connection,
                work_id,
                work["last_seen"],
                work["rating"],
                work["memo"],
            )
        refresh_work_summary(connection, work_id)


def delete_work(work_id):
    with database() as connection:
        connection.execute("DELETE FROM works WHERE id = ?", (work_id,))


def record_viewing(work_id, viewed_date, rating, memo):
    """見た記録を追加し、回数を1増やす。"""
    with database() as connection:
        insert_viewing(connection, work_id, viewed_date, rating, memo)
        connection.execute(
            "UPDATE works SET times_seen = times_seen + 1 WHERE id = ?",
            (work_id,),
        )
        refresh_work_summary(connection, work_id)


def delete_viewing(viewing_id):
    """履歴を1件削除し、回数を0未満にならないよう減らす。"""
    with database() as connection:
        viewing = connection.execute(
            "SELECT work_id FROM viewings WHERE id = ?", (viewing_id,)
        ).fetchone()
        if viewing is None:
            return
        work_id = viewing["work_id"]
        connection.execute("DELETE FROM viewings WHERE id = ?", (viewing_id,))
        connection.execute(
            "UPDATE works SET times_seen = MAX(times_seen - 1, 0) WHERE id = ?",
            (work_id,),
        )
        refresh_work_summary(connection, work_id)


def rating_to_number(label):
    return None if label == "未評価" else int(label.replace("★", ""))


def number_to_rating(value):
    return "未評価" if value is None else f"★{value}"


def average_to_text(value):
    return "未評価" if value is None else f"★平均{value:.1f}"


def stars_html(value):
    """評価を金色と薄いグレーの星で表示するHTMLにする。"""
    if value is None:
        return '<span style="color:#858a91;">未評価</span>'
    stars = []
    for position in range(5):
        fill = max(0.0, min(1.0, value - position))
        if fill == 1:
            style = "color:#d7a500;"
        elif fill == 0:
            style = "color:#d4d8dd;"
        else:
            percent = round(fill * 100)
            style = (
                "background:linear-gradient(90deg,#d7a500 "
                f"{percent}%,#d4d8dd {percent}%);"
                "-webkit-background-clip:text;-webkit-text-fill-color:transparent;"
            )
        stars.append(f'<span style="{style}">★</span>')
    return "".join(stars)


def read_form_values(prefix, current=None):
    """画面の入力欄から値を受け取り、保存用の辞書にまとめる。"""
    current = current or {}
    title = st.text_input(
        "作品名（必須）",
        value=current.get("title", ""),
        key=f"{prefix}_title",
    )
    reading = st.text_input(
        "よみがな（任意）",
        value=current.get("reading", ""),
        key=f"{prefix}_reading",
    )
    genre = st.selectbox(
        "ジャンル",
        GENRES,
        index=GENRES.index(current["genre"]) if current.get("genre") in GENRES else 0,
        key=f"{prefix}_genre",
    )
    rating_label = st.selectbox(
        "評価",
        RATING_LABELS,
        index=RATING_LABELS.index(number_to_rating(current.get("rating"))),
        key=f"{prefix}_rating",
    )
    has_date = st.checkbox(
        "最後に見た日を記録する",
        value=bool(current.get("last_seen")),
        key=f"{prefix}_has_date",
    )
    last_seen = None
    if has_date:
        default_date = (
            date.fromisoformat(current["last_seen"])
            if current.get("last_seen")
            else date.today()
        )
        last_seen = st.date_input(
            "最後に見た日",
            value=default_date,
            key=f"{prefix}_last_seen",
        ).isoformat()
    times_seen = st.number_input(
        "回数",
        min_value=0 if prefix.startswith("edit_") else 1,
        step=1,
        value=int(current.get("times_seen", 1)),
        key=f"{prefix}_times_seen",
    )
    memo = st.text_area(
        "メモ（任意）",
        value=current.get("memo", ""),
        key=f"{prefix}_memo",
    )
    progress = st.text_area(
        "進捗メモ（任意）",
        value=current.get("progress", ""),
        key=f"{prefix}_progress",
    )
    return {
        "title": title.strip(),
        "reading": reading.strip(),
        "genre": genre,
        "rating": rating_to_number(rating_label),
        "last_seen": last_seen,
        "times_seen": int(times_seen),
        "memo": memo.strip(),
        "progress": progress.strip(),
    }


def days_ago_text(last_seen):
    if not last_seen:
        return "未記入"
    days = (date.today() - date.fromisoformat(last_seen)).days
    if days == 0:
        return "今日"
    if days < 0:
        return "未来の日付"
    if days < 365:
        return f"約{days}日前"
    return f"約{days // 365}年前"


def last_seen_display(last_seen):
    if not last_seen:
        return "未記入"
    return f"{last_seen}（{days_ago_text(last_seen)}）"


def make_csv(works):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(CSV_COLUMNS)
    for work in works:
        writer.writerow(
            [
                work["title"],
                work["reading"],
                work["genre"],
                average_to_text(work["average_rating"])
                if work["average_rating"] is not None
                else "",
                work["last_seen"] or "",
                work["times_seen"],
                work["latest_memo"],
                work["progress"],
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def parse_csv(contents):
    """CSVの列と各行を確認し、読み込んだ評価を初回履歴用に整える。"""
    reader = csv.DictReader(io.StringIO(contents, newline=""))
    if reader.fieldnames != list(CSV_COLUMNS):
        raise ValueError("CSVの列名または列順が指定と異なります。")

    works = []
    for line_number, row in enumerate(reader, start=2):
        if None in row:
            raise ValueError(f"{line_number}行目の列数が正しくありません。")
        title = (row["作品名"] or "").strip()
        genre = (row["ジャンル"] or "").strip()
        if not title:
            raise ValueError(f"{line_number}行目の作品名が空欄です。")
        if genre not in GENRES:
            raise ValueError(f"{line_number}行目のジャンルが正しくありません。")

        rating_text = (row["評価"] or "").strip()
        if rating_text in ("", "未評価"):
            rating = None
        else:
            if rating_text.startswith("★平均"):
                rating_text = rating_text[len("★平均") :]
            elif rating_text.startswith("★"):
                rating_text = rating_text[1:]
            try:
                average = float(rating_text)
            except ValueError as error:
                raise ValueError(f"{line_number}行目の評価が正しくありません。") from error
            if not 1 <= average <= 5:
                raise ValueError(f"{line_number}行目の評価が正しくありません。")
            rating = math.floor(average + 0.5)

        date_text = (row["最後に見た日"] or "").strip()
        if date_text:
            try:
                date.fromisoformat(date_text)
            except ValueError as error:
                raise ValueError(
                    f"{line_number}行目の日付はYYYY-MM-DD形式で入力してください。"
                ) from error

        times_text = (row["回数"] or "").strip()
        try:
            times_seen = int(times_text) if times_text else 1
        except ValueError as error:
            raise ValueError(f"{line_number}行目の回数は整数で入力してください。") from error
        if times_seen < 1:
            raise ValueError(f"{line_number}行目の回数は1以上で入力してください。")

        works.append(
            {
                "title": title,
                "reading": (row["よみがな"] or "").strip(),
                "genre": genre,
                "rating": rating,
                "last_seen": date_text or None,
                "times_seen": times_seen,
                "memo": (row["メモ"] or "").strip(),
                "progress": (row["進捗メモ"] or "").strip(),
            }
        )
    return works


def import_works(works):
    """CSVを追加・上書きし、評価・メモを履歴として保存する。"""
    added = 0
    updated = 0
    with database() as connection:
        for work in works:
            existing = connection.execute(
                "SELECT id FROM works WHERE title = ? AND genre = ?",
                (work["title"], work["genre"]),
            ).fetchone()
            if existing:
                work_id = existing["id"]
                connection.execute(
                    """
                    UPDATE works
                    SET reading = ?, times_seen = ?, progress = ?
                    WHERE id = ?
                    """,
                    (work["reading"], work["times_seen"], work["progress"], work_id),
                )
                latest = connection.execute(
                    """
                    SELECT id FROM viewings
                    WHERE work_id = ?
                    ORDER BY created_at DESC, id DESC
                    LIMIT 1
                    """,
                    (work_id,),
                ).fetchone()
                if latest:
                    connection.execute(
                        """
                        UPDATE viewings SET viewed_date = ?, rating = ?, memo = ?
                        WHERE id = ?
                        """,
                        (
                            work["last_seen"],
                            work["rating"],
                            work["memo"],
                            latest["id"],
                        ),
                    )
                elif work["rating"] is not None or work["last_seen"] or work["memo"]:
                    insert_viewing(
                        connection,
                        work_id,
                        work["last_seen"],
                        work["rating"],
                        work["memo"],
                    )
                updated += 1
            else:
                cursor = connection.execute(
                    """
                    INSERT INTO works
                        (title, reading, genre, rating, last_seen, times_seen, memo, progress)
                    VALUES
                        (:title, :reading, :genre, :rating, :last_seen,
                         :times_seen, :memo, :progress)
                    """,
                    work,
                )
                work_id = cursor.lastrowid
                if work["rating"] is not None or work["last_seen"] or work["memo"]:
                    insert_viewing(
                        connection,
                        work_id,
                        work["last_seen"],
                        work["rating"],
                        work["memo"],
                    )
                added += 1
            refresh_work_summary(connection, work_id)
    return added, updated


def render_record_form(work_id, prefix):
    """作品の履歴を入力し、保存ボタンで新しい記録を追加する。"""
    has_date = st.checkbox(
        "見た日を記録する",
        value=True,
        key=f"{prefix}_has_date",
    )
    viewed_date = None
    if has_date:
        viewed_date = st.date_input(
            "見た日",
            value=date.today(),
            key=f"{prefix}_date",
        ).isoformat()
    rating_label = st.selectbox(
        "評価",
        RATING_LABELS,
        key=f"{prefix}_rating",
    )
    memo = st.text_area("感想メモ", key=f"{prefix}_memo")
    if st.button("保存", key=f"{prefix}_save"):
        record_viewing(
            work_id,
            viewed_date,
            rating_to_number(rating_label),
            memo.strip(),
        )
        st.session_state[f"record_open_{prefix}"] = False
        st.session_state["record_saved"] = True
        st.rerun()


def render_list_tab():
    # SQLiteから作品を読み込み、検索・絞り込み・並び替えを行う。
    works = get_works()
    counts = {genre: sum(work["genre"] == genre for work in works) for genre in GENRES}
    count_text = "、".join(f"{genre}{counts[genre]}件" for genre in GENRES)
    st.markdown(f"**全{len(works)}件（{count_text}）**")

    search_column, genre_column, sort_column = st.columns([2, 1, 1])
    with search_column:
        search_text = st.text_input("作品名で検索", key="list_search")
    with genre_column:
        selected_genre = st.selectbox("ジャンルで絞り込み", ("すべて",) + GENRES)
    with sort_column:
        sort_order = st.selectbox(
            "並び替え",
            ("あいうえお順", "最後に見た日が新しい順", "評価が高い順"),
        )

    filtered = [
        work
        for work in works
        if search_text.casefold() in work["title"].casefold()
        and (selected_genre == "すべて" or work["genre"] == selected_genre)
    ]
    if sort_order == "最後に見た日が新しい順":
        filtered.sort(
            key=lambda work: (work["last_seen"] is not None, work["last_seen"] or ""),
            reverse=True,
        )
    elif sort_order == "評価が高い順":
        filtered.sort(
            key=lambda work: (
                work["average_rating"] is not None,
                work["average_rating"] or 0,
            ),
            reverse=True,
        )
    else:
        filtered.sort(
            key=lambda work: (work["reading"] or work["title"]).casefold()
        )

    if not filtered:
        st.info("該当する作品はありません。")
        return

    for work in filtered:
        background, stripe = GENRE_COLORS.get(work["genre"], GENRE_COLORS["その他"])
        container_key = f"work_card_{work['id']}"
        with st.container(border=True, key=container_key):
            st.markdown(
                f"<style>.st-key-{container_key}{{background:{background};"
                f"border-left:4px solid {stripe};padding:0.75rem;}}</style>",
                unsafe_allow_html=True,
            )
            title_button_key = f"open_work_{work['id']}"
            st.markdown(
                f"<style>.st-key-{title_button_key} button{{font-size:1.5rem;"
                "font-weight:700;line-height:1.4;color:#263b55;}"
                f".st-key-{title_button_key} button "
                "[data-testid=\"stMarkdownContainer\"] p{"
                "font-size:24px!important;font-weight:700!important;"
                "line-height:1.4!important;color:#263b55!important;}"
                f".st-key-{title_button_key} button:hover{{"
                "text-decoration:underline;color:#12569a;}}</style>",
                unsafe_allow_html=True,
            )
            if st.button(
                work["title"],
                key=title_button_key,
                type="tertiary",
            ):
                st.session_state["selected_work_id"] = work["id"]
                st.rerun()
            st.markdown(stars_html(work["average_rating"]), unsafe_allow_html=True)
            st.caption(
                f"{work['genre']} ・ {average_to_text(work['average_rating'])} ・ "
                f"{work['times_seen']}回 ・ 最後に見た日 "
                f"{last_seen_display(work['last_seen'])}"
            )
            if work["latest_memo"]:
                preview = textwrap.shorten(
                    work["latest_memo"].replace("\n", " "),
                    width=120,
                    placeholder="…",
                )
                st.caption(f"最新の感想：{preview}")
            if work["progress"]:
                st.write(f"進捗メモ：{work['progress']}")
            record_prefix = f"list_record_{work['id']}"
            record_state_key = f"record_open_{record_prefix}"
            if st.button("記録", key=f"open_record_{work['id']}"):
                st.session_state[record_state_key] = not st.session_state.get(
                    record_state_key, False
                )
            if st.session_state.get(record_state_key, False):
                render_record_form(work["id"], record_prefix)


def render_detail(work_id):
    if st.button("一覧に戻る", key="return_to_list"):
        st.session_state["selected_work_id"] = None
        st.rerun()
    work = get_work(work_id)
    if work is None:
        st.warning("この作品は削除されています。")
        return

    st.title(work["title"])
    st.write(f"ジャンル：{work['genre']}")
    st.markdown(stars_html(work["average_rating"]), unsafe_allow_html=True)
    st.write(f"総合評価：{average_to_text(work['average_rating'])}")
    st.write(f"回数：{work['times_seen']}回")
    st.write(f"最後に見た日：{last_seen_display(work['last_seen'])}")
    if work["progress"]:
        st.write(f"進捗メモ：{work['progress']}")

    record_prefix = f"detail_record_{work_id}"
    record_state_key = f"record_open_{record_prefix}"
    if st.button("記録を追加", key=f"toggle_detail_record_{work_id}"):
        st.session_state[record_state_key] = not st.session_state.get(
            record_state_key, False
        )
    if st.session_state.get(record_state_key, False):
        render_record_form(work_id, record_prefix)

    histories = get_viewings(work_id)
    if not histories:
        st.info("履歴はまだありません。")
        return
    for history in histories:
        with st.container(border=True):
            viewed_date = (
                date.fromisoformat(history["viewed_date"]).strftime("%Y/%m/%d")
                if history["viewed_date"]
                else "日付未記入"
            )
            st.write(viewed_date)
            st.markdown(stars_html(history["rating"]), unsafe_allow_html=True)
            if history["memo"]:
                st.write(history["memo"])
            else:
                st.caption("感想メモなし")
            if st.button("この記録を削除", key=f"delete_viewing_{history['id']}"):
                delete_viewing(history["id"])
                st.rerun()


def render_add_tab():
    st.subheader("作品を追加")
    work = read_form_values("add")
    if st.button("保存", key="add_save"):
        if not work["title"]:
            st.error("作品名を入力してください。")
        else:
            try:
                save_new_work(work)
            except sqlite3.IntegrityError:
                st.error("同じ作品名・ジャンルの記録があります。編集・削除タブをご利用ください。")
            else:
                st.success("作品を保存しました。")


def render_edit_tab():
    works = get_works()
    if not works:
        st.info("編集できる作品がありません。")
        return
    selected_id = st.selectbox(
        "編集する作品",
        [work["id"] for work in works],
        format_func=lambda work_id: next(
            f"{work['title']}（{work['genre']}）"
            for work in works
            if work["id"] == work_id
        ),
    )
    current = next(work for work in works if work["id"] == selected_id)
    st.subheader("内容を編集")
    edited = read_form_values(f"edit_{selected_id}", current)
    if st.button("変更を保存", key=f"edit_save_{selected_id}"):
        if not edited["title"]:
            st.error("作品名を入力してください。")
        else:
            try:
                update_work(selected_id, edited)
            except sqlite3.IntegrityError:
                st.error("同じ作品名・ジャンルの記録があります。")
            else:
                st.success("変更を保存しました。")

    st.divider()
    st.subheader("作品を削除")
    confirmed = st.checkbox(
        "この作品を削除することを確認しました",
        key=f"delete_confirm_{selected_id}",
    )
    if st.button("削除", key=f"delete_{selected_id}"):
        if not confirmed:
            st.warning("削除するには確認チェックを付けてください。")
        else:
            delete_work(selected_id)
            st.success("作品を削除しました。")
            st.rerun()


def render_backup_tab():
    st.subheader("CSVバックアップ")
    st.caption(
        "Render無料プランでは、再起動時にデータが消えることがあります。定期的に保存してください。"
    )
    st.download_button(
        "全記録をCSVでダウンロード",
        data=make_csv(get_works()),
        file_name="works.csv",
        mime="text/csv",
    )

    st.subheader("CSVから読み込む")
    uploaded_file = st.file_uploader("読み込むCSVファイル", type=["csv"])
    if st.button("CSVを読み込む"):
        if uploaded_file is None:
            st.error("先にCSVファイルを選択してください。")
        else:
            try:
                csv_text = uploaded_file.getvalue().decode("utf-8-sig")
                imported = parse_csv(csv_text)
                added, updated = import_works(imported)
            except (UnicodeDecodeError, csv.Error, ValueError) as error:
                st.error(f"CSVを読み込めませんでした：{error}")
            else:
                st.success(f"読み込みました（新規{added}件、上書き{updated}件）。")


st.set_page_config(page_title="作品記録", page_icon="📚", layout="wide")
initialize_database()
st.sidebar.caption("このアプリは公開URLから誰でも閲覧・編集できます。")

if st.session_state.pop("record_saved", False):
    st.success("記録を保存しました。")

if st.session_state.get("selected_work_id") is not None:
    render_detail(st.session_state["selected_work_id"])
else:
    st.title("作品記録")
    list_tab, add_tab, edit_tab, backup_tab = st.tabs(
        ("一覧・検索", "追加", "編集・削除", "バックアップ")
    )
    with list_tab:
        render_list_tab()
    with add_tab:
        render_add_tab()
    with edit_tab:
        render_edit_tab()
    with backup_tab:
        render_backup_tab()
