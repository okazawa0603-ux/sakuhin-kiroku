import csv
import io
import sqlite3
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


@contextmanager
def database():
    """SQLite接続を開き、処理後に必ず閉じる。"""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database():
    """初回だけテーブルとサンプル作品を用意する。"""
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
        initialized = connection.execute(
            "SELECT value FROM settings WHERE key = 'sample_data_initialized'"
        ).fetchone()
        if initialized is None:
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


def get_works():
    """SQLiteから作品を読み込み、一覧表示に渡す。"""
    with database() as connection:
        return [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM works ORDER BY id"
            ).fetchall()
        ]


def save_new_work(work):
    """入力された作品をSQLiteに新規保存する。"""
    with database() as connection:
        connection.execute(
            """
            INSERT INTO works
                (title, reading, genre, rating, last_seen, times_seen, memo, progress)
            VALUES
                (:title, :reading, :genre, :rating, :last_seen, :times_seen, :memo, :progress)
            """,
            work,
        )


def update_work(work_id, work):
    """編集内容をSQLiteに保存する。"""
    with database() as connection:
        connection.execute(
            """
            UPDATE works
            SET title = :title, reading = :reading, genre = :genre,
                rating = :rating, last_seen = :last_seen,
                times_seen = :times_seen, memo = :memo, progress = :progress
            WHERE id = :id
            """,
            {**work, "id": work_id},
        )


def delete_work(work_id):
    with database() as connection:
        connection.execute("DELETE FROM works WHERE id = ?", (work_id,))


def mark_watched_again(work_id):
    """「もう1回見た」を押した作品の回数と最終日を更新する。"""
    with database() as connection:
        connection.execute(
            """
            UPDATE works
            SET times_seen = times_seen + 1, last_seen = ?
            WHERE id = ?
            """,
            (date.today().isoformat(), work_id),
        )


def rating_to_number(label):
    return None if label == "未評価" else int(label.replace("★", ""))


def number_to_rating(value):
    return "未評価" if value is None else f"★{value}"


def read_form_values(prefix, current=None):
    """入力欄の値を、保存用の辞書にまとめる。"""
    current = current or {}
    title = st.text_input("作品名（必須）", value=current.get("title", ""), key=f"{prefix}_title")
    reading = st.text_input("よみがな（任意）", value=current.get("reading", ""), key=f"{prefix}_reading")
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
        min_value=1,
        step=1,
        value=int(current.get("times_seen", 1)),
        key=f"{prefix}_times_seen",
    )
    memo = st.text_area("メモ（任意）", value=current.get("memo", ""), key=f"{prefix}_memo")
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
                number_to_rating(work["rating"]) if work["rating"] is not None else "",
                work["last_seen"] or "",
                work["times_seen"],
                work["memo"],
                work["progress"],
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def parse_csv(contents):
    """CSVの列と各行を確認し、保存できる形に整える。"""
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
            if rating_text.startswith("★"):
                rating_text = rating_text[1:]
            if rating_text not in ("1", "2", "3", "4", "5"):
                raise ValueError(f"{line_number}行目の評価が正しくありません。")
            rating = int(rating_text)

        date_text = (row["最後に見た日"] or "").strip()
        if date_text:
            try:
                date.fromisoformat(date_text)
            except ValueError as error:
                raise ValueError(f"{line_number}行目の日付はYYYY-MM-DD形式で入力してください。") from error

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
    """CSVの作品を追加し、同じ作品名・ジャンルなら内容を更新する。"""
    added = 0
    updated = 0
    with database() as connection:
        for work in works:
            existing = connection.execute(
                "SELECT id FROM works WHERE title = ? AND genre = ?",
                (work["title"], work["genre"]),
            ).fetchone()
            if existing:
                connection.execute(
                    """
                    UPDATE works
                    SET reading = :reading, rating = :rating,
                        last_seen = :last_seen, times_seen = :times_seen,
                        memo = :memo, progress = :progress
                    WHERE id = :id
                    """,
                    {**work, "id": existing["id"]},
                )
                updated += 1
            else:
                connection.execute(
                    """
                    INSERT INTO works
                        (title, reading, genre, rating, last_seen, times_seen, memo, progress)
                    VALUES
                        (:title, :reading, :genre, :rating, :last_seen,
                         :times_seen, :memo, :progress)
                    """,
                    work,
                )
                added += 1
    return added, updated


def render_list_tab():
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

    # 検索・絞り込みを行ってから、選んだ条件で並べ替える。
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
            key=lambda work: (work["rating"] is not None, work["rating"] or 0),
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
        with st.container(border=True):
            st.subheader(work["title"])
            st.caption(
                f"{work['genre']} ・ 評価 {number_to_rating(work['rating'])} ・ "
                f"{work['times_seen']}回 ・ 最後に見た日 {last_seen_display(work['last_seen'])}"
            )
            if work["memo"]:
                st.write(f"メモ：{work['memo']}")
            if work["progress"]:
                st.write(f"進捗メモ：{work['progress']}")
            if st.button("もう1回見た", key=f"seen_again_{work['id']}"):
                mark_watched_again(work["id"])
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
    st.caption("Render無料プランでは、再起動時にデータが消えることがあります。定期的に保存してください。")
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
st.title("作品記録")
st.sidebar.caption("このアプリは公開URLから誰でも閲覧・編集できます。")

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
