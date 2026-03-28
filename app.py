"""
X ポスト抽出ツール - Webアプリ版 (Streamlit)
ブラウザからアクセスして使える共有ツール
"""

import streamlit as st
import pandas as pd
import io
import sys
from datetime import datetime
from scraper import XPostExtractor

st.set_page_config(
    page_title="X ポスト抽出ツール",
    page_icon="📊",
    layout="wide",
)

st.markdown("""
<style>
    .stApp { max-width: 1200px; margin: 0 auto; }
</style>
""", unsafe_allow_html=True)

st.title("📊 X ポスト抽出ツール")
st.caption("対象アカウントのポストを一括取得 → CSV保存 → Cursorで分析")

st.divider()

# --- 認証情報 ---
with st.expander("🔑 認証情報を入力（初回のみ設定が必要）", expanded=not st.session_state.get("auth_set")):
    st.markdown("""
    **Cookie の取得手順：**
    1. ブラウザで [x.com](https://x.com) にログイン
    2. **F12**（開発者ツール）を開く
    3. **Application** タブ → 左メニュー **Cookies** → `https://x.com`
    4. 一覧から `auth_token` と `ct0` の **Value** をコピー
    """)

    col_a, col_b = st.columns(2)
    with col_a:
        auth_token = st.text_input("auth_token", type="password", key="auth_token")
    with col_b:
        ct0 = st.text_input("ct0", type="password", key="ct0")

    if auth_token and ct0:
        st.session_state["auth_set"] = True

# --- 抽出設定 ---
st.subheader("⚙️ 抽出設定")

col1, col2 = st.columns([3, 1])
with col1:
    screen_name = st.text_input(
        "対象ユーザー名（@なし）",
        placeholder="例: namaiki_school",
    )
with col2:
    count = st.number_input(
        "取得件数",
        min_value=10,
        max_value=5000,
        value=100,
        step=50,
    )

debug_mode = st.checkbox("デバッグモード（問題発生時にON）", value=False)

# --- 実行 ---
if st.button("🚀 抽出開始", type="primary", use_container_width=True):
    if not auth_token or not ct0:
        st.error("認証情報（auth_token, ct0）を入力してください")
        st.stop()
    if not screen_name:
        st.error("ユーザー名を入力してください")
        st.stop()

    clean_name = screen_name.strip().lstrip("@")

    # デバッグログ用のコンテナ
    debug_container = st.empty()
    debug_logs = []

    def capture_debug(msg):
        debug_logs.append(msg)
        if debug_mode:
            debug_container.code("\n".join(debug_logs), language="text")

    try:
        extractor = XPostExtractor(auth_token.strip(), ct0.strip(), debug=debug_mode)

        # デバッグモードならstderrをキャプチャ
        if debug_mode:
            import io as _io

            class DebugCapture:
                def write(self, msg):
                    if msg.strip():
                        debug_logs.append(msg.strip())
                        debug_container.code("\n".join(debug_logs), language="text")
                def flush(self):
                    pass

            old_stderr = sys.stderr
            sys.stderr = DebugCapture()

        with st.spinner(f"@{clean_name} のプロフィールを取得中..."):
            user_info = extractor.get_user_info(clean_name)

        st.success(
            f"**{user_info['name']}** (@{user_info['screen_name']})　"
            f"フォロワー: {user_info['followers']:,}　"
            f"総ポスト: {user_info['tweets']:,}"
        )

        progress_bar = st.progress(0, text="ポスト取得中...")

        def update_progress(current, total):
            pct = min(current / total, 1.0)
            progress_bar.progress(pct, text=f"取得中... {current}/{total} 件")

        tweets = extractor.extract(clean_name, count, callback=update_progress)

        progress_bar.progress(1.0, text=f"✅ {len(tweets)} 件取得完了！")

        if debug_mode:
            sys.stderr = old_stderr

        if not tweets:
            st.warning("ポストが見つかりませんでした")
            if debug_mode:
                st.info("上のデバッグログを確認してください。query IDが古い、またはAPIレスポンスの構造が変わっている可能性があります。")
            st.stop()

        df = pd.DataFrame(tweets)
        st.session_state["df"] = df
        st.session_state["clean_name"] = clean_name

    except ValueError as e:
        if debug_mode and 'old_stderr' in dir():
            sys.stderr = old_stderr
        st.error(str(e))
        st.stop()
    except Exception as e:
        if debug_mode and 'old_stderr' in dir():
            sys.stderr = old_stderr
        st.error(f"エラー: {e}")
        st.info(
            "認証情報が期限切れの可能性があります。"
            "ブラウザでX.comにログインし直して、Cookie を再取得してください。"
        )
        st.stop()

# --- 結果表示 ---
if "df" in st.session_state:
    df = st.session_state["df"]
    clean_name = st.session_state.get("clean_name", "user")

    st.divider()
    st.subheader("📈 サマリー")

    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("取得件数", f"{len(df):,}")
    c2.metric("平均いいね", f"{df['いいね'].mean():.0f}")
    c3.metric("平均RT", f"{df['RT'].mean():.0f}")
    c4.metric("平均表示", f"{df['表示回数'].mean():.0f}")
    c5.metric("最大いいね", f"{df['いいね'].max():,}")

    st.divider()

    # フィルタ
    st.subheader("🔍 フィルタ")
    filter_col1, filter_col2 = st.columns(2)
    with filter_col1:
        sort_by = st.selectbox("並び替え", ["日時", "いいね", "RT", "表示回数", "リプライ"], index=1)
    with filter_col2:
        exclude_rt = st.checkbox("リツイートを除外", value=True)

    display_df = df.copy()
    if exclude_rt:
        display_df = display_df[display_df["リツイート"] == False]

    display_df = display_df.sort_values(sort_by, ascending=False)

    st.dataframe(
        display_df[["日時", "本文", "いいね", "RT", "表示回数", "リプライ", "URL"]],
        use_container_width=True,
        height=500,
    )

    # CSV ダウンロード
    csv_buffer = io.StringIO()
    display_df.to_csv(csv_buffer, index=False, encoding="utf-8-sig")
    filename = f"{clean_name}_posts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"

    st.download_button(
        label="📥 CSVダウンロード",
        data=csv_buffer.getvalue().encode("utf-8-sig"),
        file_name=filename,
        mime="text/csv",
        use_container_width=True,
    )
