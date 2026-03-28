"""
X (Twitter) ポスト抽出エンジン
GraphQL API + 検索APIフォールバックで他人のアカウントからポストを一括取得する
"""

import requests
import json
import csv
import time
import re
import sys
from datetime import datetime

BEARER_TOKEN = (
    "AAAAAAAAAAAAAAAAAAAAANRILgAAAAAAnNwIzUejRCOuH5E6I8xnZz4puTs"
    "%3D1Zv7ttfk8LF81IUq16cHjhLTvJu4FA33AGWWjCpTnA"
)

USER_FEATURES = {
    "hidden_profile_subscriptions_enabled": True,
    "rweb_tipjar_consumption_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "subscriptions_verification_info_is_identity_verified_enabled": True,
    "highlights_tweets_tab_ui_enabled": True,
    "responsive_web_twitter_article_notes_tab_enabled": True,
    "subscriptions_feature_can_gift_premium": True,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "responsive_web_graphql_timeline_navigation_enabled": True,
}

TWEET_FEATURES = {
    "rweb_tipjar_consumption_enabled": True,
    "responsive_web_graphql_exclude_directive_enabled": True,
    "verified_phone_label_enabled": False,
    "creator_subscriptions_tweet_preview_api_enabled": True,
    "responsive_web_graphql_timeline_navigation_enabled": True,
    "responsive_web_graphql_skip_user_profile_image_extensions_enabled": False,
    "communities_web_enable_tweet_community_results_fetch": True,
    "c9s_tweet_anatomy_moderator_badge_enabled": True,
    "articles_preview_enabled": True,
    "responsive_web_edit_tweet_api_enabled": True,
    "graphql_is_translatable_rweb_tweet_is_translatable_enabled": True,
    "view_counts_everywhere_api_enabled": True,
    "longform_notetweets_consumption_enabled": True,
    "responsive_web_twitter_article_tweet_consumption_enabled": True,
    "tweet_awards_web_tipping_enabled": False,
    "creator_subscriptions_quote_tweet_preview_enabled": False,
    "freedom_of_speech_not_reach_fetch_enabled": True,
    "standardized_nudges_misinfo": True,
    "tweet_with_visibility_results_prefer_gql_limited_actions_policy_enabled": True,
    "rweb_video_timestamps_enabled": True,
    "longform_notetweets_rich_text_read_enabled": True,
    "longform_notetweets_inline_media_enabled": True,
    "responsive_web_enhance_cards_enabled": False,
}


def _log(msg):
    print(f"[DEBUG] {msg}", file=sys.stderr)


class XPostExtractor:
    """X (Twitter) ポスト抽出クラス"""

    def __init__(self, auth_token: str, ct0: str, debug: bool = False):
        self.debug = debug
        self.session = requests.Session()
        self.session.cookies.set("auth_token", auth_token, domain=".x.com")
        self.session.cookies.set("ct0", ct0, domain=".x.com")
        self.session.headers.update({
            "authorization": f"Bearer {BEARER_TOKEN}",
            "x-csrf-token": ct0,
            "x-twitter-active-user": "yes",
            "x-twitter-auth-type": "OAuth2Session",
            "x-twitter-client-language": "ja",
            "user-agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
        })
        self._query_ids = None

    def _log(self, msg):
        if self.debug:
            _log(msg)

    def _fetch_query_ids(self):
        """X のフロントエンドJSからGraphQL query IDを動的に取得"""
        if self._query_ids:
            return self._query_ids

        self._log("query IDを動的に取得中...")

        try:
            resp = self.session.get("https://x.com/home")
            self._log(f"メインページ取得: status={resp.status_code}, length={len(resp.text)}")
        except Exception as e:
            self._log(f"メインページ取得失敗: {e}")
            self._query_ids = {}
            return {}

        js_patterns = [
            r'https://abs\.twimg\.com/responsive-web/client-web/[^"]+\.js',
            r'https://abs\.twimg\.com/responsive-web/client-web-legacy/[^"]+\.js',
        ]

        js_urls = []
        for pattern in js_patterns:
            js_urls.extend(re.findall(pattern, resp.text))

        self._log(f"JSファイル数: {len(js_urls)}")

        # api.*.js を優先（query IDが含まれている可能性が高い）
        api_js = [u for u in js_urls if "api" in u.lower() or "endpoint" in u.lower()]
        other_js = [u for u in js_urls if u not in api_js]
        ordered_urls = api_js + other_js

        query_ids = {}
        for js_url in ordered_urls[:20]:
            try:
                js_resp = requests.get(js_url, timeout=15)
                # パターン1: {queryId:"xxx",operationName:"YYY"
                matches = re.findall(
                    r'\{queryId:"([^"]+)",operationName:"([^"]+)"',
                    js_resp.text,
                )
                # パターン2: queryId:"xxx",operationName:"YYY" (先頭の { なし)
                if not matches:
                    matches = re.findall(
                        r'queryId:"([^"]+)",operationName:"([^"]+)"',
                        js_resp.text,
                    )
                # パターン3: e.queryId="xxx" ... e.operationName="YYY"
                if not matches:
                    matches = re.findall(
                        r'queryId:\s*"([^"]+)"[^}]*operationName:\s*"([^"]+)"',
                        js_resp.text,
                    )

                for qid, name in matches:
                    query_ids[name] = qid

                if "UserTweets" in query_ids and "UserByScreenName" in query_ids:
                    self._log(f"query ID取得成功: {list(query_ids.keys())[:10]}")
                    break
            except Exception as e:
                self._log(f"JS取得失敗: {js_url[:60]}... ({e})")
                continue

        self._log(f"取得したquery ID: UserTweets={query_ids.get('UserTweets', 'なし')}, "
                  f"UserByScreenName={query_ids.get('UserByScreenName', 'なし')}")
        self._query_ids = query_ids
        return query_ids

    def _get_qid(self, operation_name: str, fallback: str) -> str:
        ids = self._fetch_query_ids()
        qid = ids.get(operation_name, fallback)
        self._log(f"{operation_name} の query ID: {qid}")
        return qid

    def get_user_id(self, screen_name: str) -> str:
        """ユーザー名 → ユーザーID"""
        qid = self._get_qid("UserByScreenName", "xc8f1g7BYqr6VTzTbvNlGw")
        url = f"https://x.com/i/api/graphql/{qid}/UserByScreenName"

        params = {
            "variables": json.dumps({
                "screen_name": screen_name,
                "withSafetyModeUserFields": True,
            }),
            "features": json.dumps(USER_FEATURES),
        }

        resp = self.session.get(url, params=params)
        self._log(f"UserByScreenName: status={resp.status_code}")
        resp.raise_for_status()
        data = resp.json()

        user_result = data["data"]["user"]["result"]
        if user_result.get("__typename") == "UserUnavailable":
            raise ValueError(f"@{screen_name} は存在しないか、アクセスできません")

        return user_result["rest_id"]

    def get_user_info(self, screen_name: str) -> dict:
        """ユーザーのプロフィール情報を取得"""
        qid = self._get_qid("UserByScreenName", "xc8f1g7BYqr6VTzTbvNlGw")
        url = f"https://x.com/i/api/graphql/{qid}/UserByScreenName"

        params = {
            "variables": json.dumps({
                "screen_name": screen_name,
                "withSafetyModeUserFields": True,
            }),
            "features": json.dumps(USER_FEATURES),
        }

        resp = self.session.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
        legacy = data["data"]["user"]["result"].get("legacy", {})

        return {
            "name": legacy.get("name", ""),
            "screen_name": legacy.get("screen_name", ""),
            "followers": legacy.get("followers_count", 0),
            "following": legacy.get("friends_count", 0),
            "tweets": legacy.get("statuses_count", 0),
            "description": legacy.get("description", ""),
        }

    # ---- メイン取得: GraphQL UserTweets ----

    def get_tweets(self, user_id: str, count: int = 100, callback=None) -> list:
        """ユーザーIDからポスト一覧を取得（ページネーション対応）"""
        tweets = self._get_tweets_graphql(user_id, count, callback)

        if not tweets:
            self._log("GraphQL UserTweetsで取得できず、SearchTimelineにフォールバック")
            tweets = self._get_tweets_search_fallback(user_id, count, callback)

        return tweets

    def _get_tweets_graphql(self, user_id: str, count: int, callback=None) -> list:
        """GraphQL UserTweets エンドポイントで取得"""
        qid = self._get_qid("UserTweets", "H8OOoI-5ZE4NxgRr8lfyWg")
        url = f"https://x.com/i/api/graphql/{qid}/UserTweets"

        tweets = []
        cursor = None
        empty_pages = 0

        while len(tweets) < count:
            variables = {
                "userId": user_id,
                "count": 20,
                "includePromotedContent": False,
                "withQuickPromoteEligibilityTweetFields": True,
                "withVoice": True,
                "withV2Timeline": True,
            }
            if cursor:
                variables["cursor"] = cursor

            params = {
                "variables": json.dumps(variables),
                "features": json.dumps(TWEET_FEATURES),
            }

            try:
                resp = self.session.get(url, params=params)
                self._log(f"UserTweets: status={resp.status_code}")

                if resp.status_code != 200:
                    self._log(f"UserTweets エラー: {resp.text[:300]}")
                    break

                data = resp.json()
            except Exception as e:
                self._log(f"UserTweets リクエスト失敗: {e}")
                break

            # レスポンス構造をデバッグ
            if self.debug:
                keys_path = []
                d = data
                for key in ["data", "user", "result", "timeline_v2", "timeline", "instructions"]:
                    if isinstance(d, dict) and key in d:
                        d = d[key]
                        keys_path.append(key)
                    else:
                        self._log(f"レスポンス構造: {' > '.join(keys_path)} で止まった (次の'{key}'がない)")
                        self._log(f"利用可能なキー: {list(d.keys()) if isinstance(d, dict) else type(d)}")
                        break

            instructions = (
                data.get("data", {})
                .get("user", {})
                .get("result", {})
                .get("timeline_v2", {})
                .get("timeline", {})
                .get("instructions", [])
            )

            if not instructions:
                # timeline_v2 がない場合、timeline で試す
                instructions = (
                    data.get("data", {})
                    .get("user", {})
                    .get("result", {})
                    .get("timeline", {})
                    .get("timeline", {})
                    .get("instructions", [])
                )

            self._log(f"instructions数: {len(instructions)}")

            new_count = 0
            next_cursor = None

            for instruction in instructions:
                itype = instruction.get("type", "")
                entries = instruction.get("entries", [])

                # TimelineAddEntries
                if entries:
                    self._log(f"  instruction type={itype}, entries数={len(entries)}")
                    for entry in entries:
                        entry_id = entry.get("entryId", "")

                        if entry_id.startswith("profile-conversation-"):
                            items = entry.get("content", {}).get("items", [])
                            for item in items:
                                tr = (
                                    item.get("item", {})
                                    .get("itemContent", {})
                                    .get("tweet_results", {})
                                    .get("result")
                                )
                                if tr and self._extract_tweet(tr, tweets):
                                    new_count += 1

                        elif entry_id.startswith("tweet-"):
                            tr = (
                                entry.get("content", {})
                                .get("itemContent", {})
                                .get("tweet_results", {})
                                .get("result")
                            )
                            if tr and self._extract_tweet(tr, tweets):
                                new_count += 1

                        elif "cursor-bottom" in entry_id:
                            next_cursor = entry.get("content", {}).get("value")

                # TimelineAddToModule (会話スレッド)
                elif itype == "TimelineAddToModule":
                    module_items = instruction.get("moduleItems", [])
                    for item in module_items:
                        tr = (
                            item.get("item", {})
                            .get("itemContent", {})
                            .get("tweet_results", {})
                            .get("result")
                        )
                        if tr and self._extract_tweet(tr, tweets):
                            new_count += 1

            self._log(f"このページで {new_count} 件取得 (合計 {len(tweets)} 件)")

            if callback:
                callback(len(tweets), count)

            if new_count == 0:
                empty_pages += 1
                if empty_pages >= 2:
                    break
            else:
                empty_pages = 0

            if next_cursor:
                cursor = next_cursor
            else:
                break

            time.sleep(1.5)

        return tweets[:count]

    # ---- フォールバック: 検索APIで取得 ----

    def _get_tweets_search_fallback(self, user_id: str, count: int, callback=None) -> list:
        """SearchTimeline APIで from:username 検索して取得"""
        # まずuser_idからscreen_nameを逆引き（キャッシュ利用）
        screen_name = self._resolve_screen_name(user_id)
        if not screen_name:
            self._log("screen_name解決できず、検索フォールバック不可")
            return []

        self._log(f"検索API使用: from:{screen_name}")

        qid = self._get_qid("SearchTimeline", "gkjsKepM6gl_HmFWoWKfgg")
        url = f"https://x.com/i/api/graphql/{qid}/SearchTimeline"

        tweets = []
        cursor = None

        while len(tweets) < count:
            variables = {
                "rawQuery": f"from:{screen_name}",
                "count": 20,
                "querySource": "typed_query",
                "product": "Latest",
            }
            if cursor:
                variables["cursor"] = cursor

            params = {
                "variables": json.dumps(variables),
                "features": json.dumps(TWEET_FEATURES),
            }

            try:
                resp = self.session.get(url, params=params)
                self._log(f"SearchTimeline: status={resp.status_code}")

                if resp.status_code != 200:
                    self._log(f"SearchTimeline エラー: {resp.text[:300]}")
                    break

                data = resp.json()
            except Exception as e:
                self._log(f"SearchTimeline リクエスト失敗: {e}")
                break

            instructions = (
                data.get("data", {})
                .get("search_by_raw_query", {})
                .get("search_timeline", {})
                .get("timeline", {})
                .get("instructions", [])
            )

            new_count = 0
            next_cursor = None

            for instruction in instructions:
                entries = instruction.get("entries", [])
                for entry in entries:
                    entry_id = entry.get("entryId", "")

                    if entry_id.startswith("tweet-"):
                        tr = (
                            entry.get("content", {})
                            .get("itemContent", {})
                            .get("tweet_results", {})
                            .get("result")
                        )
                        if tr and self._extract_tweet(tr, tweets):
                            new_count += 1

                    elif "cursor-bottom" in entry_id:
                        next_cursor = entry.get("content", {}).get("value")

            self._log(f"検索: このページで {new_count} 件取得 (合計 {len(tweets)} 件)")

            if callback:
                callback(len(tweets), count)

            if new_count == 0:
                break

            if next_cursor:
                cursor = next_cursor
            else:
                break

            time.sleep(2)

        return tweets[:count]

    def _resolve_screen_name(self, user_id: str) -> str:
        """user_id から screen_name を取得（キャッシュとして get_user_info の結果を利用）"""
        qid = self._get_qid("UserByRestId", "tD8zKvQzwY3kdx5yz6YmOw")
        url = f"https://x.com/i/api/graphql/{qid}/UserByRestId"

        params = {
            "variables": json.dumps({"userId": user_id, "withSafetyModeUserFields": True}),
            "features": json.dumps(USER_FEATURES),
        }

        try:
            resp = self.session.get(url, params=params)
            if resp.status_code == 200:
                data = resp.json()
                return (
                    data.get("data", {})
                    .get("user", {})
                    .get("result", {})
                    .get("legacy", {})
                    .get("screen_name", "")
                )
        except Exception:
            pass

        return ""

    def _extract_tweet(self, tweet_result: dict, tweets: list) -> bool:
        """1件のツイートデータを解析してリストに追加"""
        try:
            if "tweet" in tweet_result:
                tweet_result = tweet_result["tweet"]
            if tweet_result.get("__typename") == "TweetWithVisibilityResults":
                tweet_result = tweet_result.get("tweet", tweet_result)
            if tweet_result.get("__typename") == "TweetTombstone":
                return False

            legacy = tweet_result.get("legacy", {})
            core = tweet_result.get("core", {})
            user_legacy = (
                core.get("user_results", {})
                .get("result", {})
                .get("legacy", {})
            )

            tweet_id = legacy.get("id_str", "")
            if not tweet_id:
                return False

            if any(t["id"] == tweet_id for t in tweets):
                return False

            screen_name = user_legacy.get("screen_name", "")
            is_retweet = "retweeted_status_result" in legacy
            text = legacy.get("full_text", "")

            created_at = legacy.get("created_at", "")
            try:
                dt = datetime.strptime(created_at, "%a %b %d %H:%M:%S %z %Y")
                date_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            except (ValueError, TypeError):
                date_str = created_at

            views_raw = tweet_result.get("views", {}).get("count", "0")
            views = int(views_raw) if views_raw and views_raw.isdigit() else 0

            tweets.append({
                "id": tweet_id,
                "日時": date_str,
                "本文": text,
                "いいね": legacy.get("favorite_count", 0),
                "RT": legacy.get("retweet_count", 0),
                "リプライ": legacy.get("reply_count", 0),
                "表示回数": views,
                "ブックマーク": legacy.get("bookmark_count", 0),
                "引用RT": legacy.get("quote_count", 0),
                "リツイート": is_retweet,
                "URL": f"https://x.com/{screen_name}/status/{tweet_id}",
            })
            return True

        except Exception as e:
            if self.debug:
                _log(f"ツイート解析エラー: {e}")
            return False

    def extract(self, screen_name: str, count: int = 100, callback=None) -> list:
        """メイン: ユーザー名を指定してポストを一括取得"""
        user_id = self.get_user_id(screen_name)
        self._log(f"user_id: {user_id}")
        self._screen_name_cache = screen_name
        return self.get_tweets(user_id, count, callback)

    def _resolve_screen_name(self, user_id: str) -> str:
        """user_id → screen_name（キャッシュ優先）"""
        if hasattr(self, "_screen_name_cache") and self._screen_name_cache:
            return self._screen_name_cache

        qid = self._get_qid("UserByRestId", "tD8zKvQzwY3kdx5yz6YmOw")
        url = f"https://x.com/i/api/graphql/{qid}/UserByRestId"
        params = {
            "variables": json.dumps({"userId": user_id, "withSafetyModeUserFields": True}),
            "features": json.dumps(USER_FEATURES),
        }
        try:
            resp = self.session.get(url, params=params)
            if resp.status_code == 200:
                return (
                    resp.json().get("data", {})
                    .get("user", {}).get("result", {})
                    .get("legacy", {}).get("screen_name", "")
                )
        except Exception:
            pass
        return ""

    @staticmethod
    def save_csv(tweets: list, filename: str):
        """CSV保存（Excel対応のBOM付きUTF-8）"""
        if not tweets:
            return
        with open(filename, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=tweets[0].keys())
            writer.writeheader()
            writer.writerows(tweets)


def main():
    """CLI実行用"""
    print("=" * 50)
    print("  X (Twitter) ポスト抽出ツール")
    print("=" * 50)
    print()

    auth_token = input("auth_token を入力: ").strip()
    ct0 = input("ct0 を入力: ").strip()
    screen_name = input("対象ユーザー名 (@なし): ").strip().lstrip("@")

    count_str = input("取得件数 (デフォルト100): ").strip()
    count = int(count_str) if count_str else 100

    debug = input("デバッグモード? (y/N): ").strip().lower() == "y"

    print()
    print(f"@{screen_name} のポストを {count} 件取得中...")

    extractor = XPostExtractor(auth_token, ct0, debug=debug)

    def progress(current, total):
        print(f"  {current}/{total} 件取得済み")

    tweets = extractor.extract(screen_name, count, callback=progress)

    filename = f"{screen_name}_posts_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    extractor.save_csv(tweets, filename)

    print()
    print(f"完了! {len(tweets)} 件を {filename} に保存しました")


if __name__ == "__main__":
    main()
