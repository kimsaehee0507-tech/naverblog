from flask import Flask, render_template, request, jsonify, g, redirect, url_for, flash
import requests
import json
import urllib.parse
import sqlite3
import random # User-Agent 랜덤 선택을 위해 추가
import time # 재시도 간격을 위해 추가
from html.parser import HTMLParser
from bs4 import BeautifulSoup 

# -----------------------------------------------
# 1. Flask 앱 객체 생성 및 설정 (최상단)
# -----------------------------------------------
app = Flask(__name__)
app.config['SECRET_KEY'] = 'a_very_secret_key_for_flash'

# === 데이터베이스 설정 ===
DATABASE = 'search_rankings.db'

def get_db():
    """데이터베이스 연결 객체를 가져오거나 새로 생성합니다."""
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row
    return db

@app.teardown_appcontext
def close_connection(exception):
    """요청이 끝날 때 데이터베이스 연결을 닫습니다."""
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    """데이터베이스 테이블을 초기화합니다. (검색어 랭킹 테이블 및 블로그 게시글 테이블)"""
    with app.app_context():
        db = get_db()
        cursor = db.cursor()
        
        # 1. search_count 테이블 생성
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS search_count (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT NOT NULL UNIQUE,
                count INTEGER NOT NULL DEFAULT 1
            )
        """)

        # 2. blog_posts 테이블 생성
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS blog_posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        db.commit()

# === 블로그 포스트 데이터베이스 기능 ===

def get_all_posts():
    """모든 블로그 포스트를 최신순으로 조회합니다."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT id, title, content, created_at FROM blog_posts ORDER BY created_at DESC")
    return cursor.fetchall()

def get_post_by_id(post_id):
    """특정 ID의 블로그 포스트를 조회합니다."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("SELECT id, title, content, created_at FROM blog_posts WHERE id = ?", (post_id,))
    return cursor.fetchone()

def insert_post(title, content):
    """새로운 블로그 포스트를 삽입합니다."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("INSERT INTO blog_posts (title, content) VALUES (?, ?)", (title, content))
    db.commit()

# === 검색어 랭킹 데이터베이스 기능 ===
def record_search_keyword(keyword):
    """검색어를 DB에 기록하거나 카운트를 증가시킵니다."""
    db = get_db()
    cursor = db.cursor()
    cursor.execute("""
        INSERT INTO search_count (keyword, count) 
        VALUES (?, 1)
        ON CONFLICT(keyword) DO UPDATE SET count = count + 1
    """, (keyword,))
    db.commit()

# === 네이버 API 설정 ===
NAVER_CLIENT_ID = "jWqcgS5X8aiAYft_W9y2" 
NAVER_CLIENT_SECRET = "tHufVkdsZ6"
# ===============================================

# HTML 태그 제거 및 디코딩을 위한 클래스
class MLStripper(HTMLParser):
    def __init__(self):
        super().__init__()
        self.reset()
        self.strict = False
        self.convert_charrefs= True
        self.text = []
    def handle_data(self, d):
        self.text.append(d)
    def get_data(self):
        return ''.join(self.text)

def strip_tags(html):
    s = MLStripper()
    s.feed(html)
    return s.get_data()


# --- Melon 차트 스크래핑 함수 (헤더 강화 및 오류 처리 로직 개선) ---
def get_melon_chart_data():
    """Melon 실시간 차트 데이터를 웹 스크래핑하여 가져옵니다.
    User-Agent를 강화하고 요청 실패 시 재시도 로직을 포함합니다."""
    
    # 봇 감지 회피를 위해 여러 User-Agent 중 하나를 랜덤으로 선택합니다.
    USER_AGENTS = [
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.1 Safari/605.1.15',
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:109.0) Gecko/20100101 Firefox/120.0',
    ]

    URL = "https://www.melon.com/chart/index.htm"
    MAX_RETRIES = 3 # 최대 재시도 횟수
    
    # 재시도 로직 추가
    for attempt in range(MAX_RETRIES):
        # 매 시도마다 새로운 User-Agent를 선택하고 추가 헤더를 설정합니다.
        headers = {
            'User-Agent': random.choice(USER_AGENTS),
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7',
            'Referer': 'https://www.melon.com/', # Referer 추가 (멜론 메인 페이지에서 온 것처럼)
        }
        
        try:
            print(f"[{attempt + 1}/{MAX_RETRIES}] Melon 차트 스크래핑 시도 중...")
            response = requests.get(URL, headers=headers, timeout=10) # Timeout 설정 추가 (10초)
            response.raise_for_status() # HTTP 오류(4xx, 5xx) 발생 시 예외 발생

            soup = BeautifulSoup(response.text, 'html.parser')
            
            # 멜론 차트 테이블의 곡 정보 행을 선택하는 셀렉터 (data-song-no 속성이 있는 tr)
            chart_rows = soup.select('tr[data-song-no]') 
            
            # 데이터 추출 실패 진단 로직
            if not chart_rows:
                print("경고: 차트 데이터 행을 찾을 수 없습니다. (셀렉터 문제 또는 멜론의 접근 차단 가능성)")
                if attempt < MAX_RETRIES - 1:
                    print("재시도합니다...")
                    time.sleep(2) # 재시도 전 대기
                    continue
                else:
                    return [] # 최종 실패

            chart_data = []
            for rank, row in enumerate(chart_rows, 1):
                
                # 곡 제목 셀렉터 (title 속성 확인으로 안정성 강화)
                title_element = row.select_one('div.ellipsis.rank01 a[title]')
                title = title_element.text.strip() if title_element else '제목 정보 없음'
                
                # 아티스트 이름 셀렉터
                artist_element = row.select_one('div.ellipsis.rank02 a[href*="artistId"]') # artistId가 포함된 a 태그를 선택하여 정확도 높임
                artist = artist_element.text.strip() if artist_element else '아티스트 정보 없음'
                
                song = {
                    'rank': rank, 
                    'title': title,
                    'artist': artist
                }
                chart_data.append(song)
                
                # 100위까지만 스크래핑
                if rank >= 100:
                    break
                    
            print("Melon 차트 스크래핑 성공.")
            return chart_data # 성공적으로 데이터를 가져왔다면 반환하고 함수 종료
            
        except requests.exceptions.HTTPError as e:
            print(f"HTTP 오류 발생 (상태 코드: {e.response.status_code}): 멜론이 요청을 거부했습니다. {e}")
        except requests.exceptions.Timeout as e:
            print(f"요청 시간 초과 오류 발생: {e}")
        except requests.exceptions.RequestException as e:
            # 기타 요청 오류 (DNS 오류, 연결 끊김 등)
            print(f"일반 요청 오류 발생: {e}")
        
        # 마지막 시도가 아니면 잠시 대기 후 재시도
        if attempt < MAX_RETRIES - 1:
            print(f"2초 후 재시도합니다...")
            time.sleep(2)
        else:
            print("최대 재시도 횟수 초과. Melon 차트 스크래핑에 최종 실패했습니다.")
            return []
    
    return [] # 모든 시도 실패 시 빈 리스트 반환


# === 라우팅 및 비즈니스 로직 ===

# 1) 서비스 홈: 루트('/')에서 index.html 보여주기
@app.route('/')
def home():
    """서비스 홈 페이지 (카드 3개 있는 화면)"""
    return render_template('index.html')

# 2) 멜론 차트: /melon에서만 열리게
@app.route('/melon')
def melon_chart():
    """멜론 차트 페이지"""
    chart_data = get_melon_chart_data()
    if not chart_data:
        flash('멜론 차트 데이터를 가져오는 데 실패했습니다. 서버가 요청을 차단했을 수 있습니다.', 'error')
    return render_template('melon.html', chart=chart_data)

# (선택) /index 로 들어와도 홈으로 돌려보내고 싶으면
@app.route('/index')
def home_redirect():
    return redirect(url_for('home'))


@app.route('/ranking')
def ranking():
    """검색어 랭킹 페이지를 렌더링하고 DB에서 랭킹 데이터를 가져와 전달합니다."""
    db = get_db()
    cursor = db.cursor()
    # 검색 횟수가 많은 순서대로 상위 10개 키워드를 조회
    cursor.execute("""
        SELECT keyword, count FROM search_count 
        ORDER BY count DESC 
        LIMIT 10
    """)
    top_keywords = cursor.fetchall()
    
    # 결과를 딕셔너리 리스트로 변환
    ranking_data = [{'rank': i+1, 'keyword': row['keyword'], 'count': row['count']} 
                    for i, row in enumerate(top_keywords)]
    
    # NOTE: 'ranking.html' 템플릿 파일이 필요합니다.
    return render_template('ranking.html', rankings=ranking_data)

@app.route('/search')
def search():
    """검색 요청을 처리하고 네이버 API 결과를 JSON 형태로 반환하며, 검색어를 DB에 기록합니다."""
    keyword = request.args.get('keyword')
    if not keyword:
        return jsonify({'items': []})

    # 1. 검색어 DB에 기록
    record_search_keyword(keyword)

    # 2. 네이버 API 검색 로직
    search_query = f"맛집 {keyword}"
    enc_text = urllib.parse.quote(search_query) 
    
    url = f"https://openapi.naver.com/v1/search/blog.json?query={enc_text}&display=10&start=1&sort=sim"
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET
    }

    try:
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            data = response.json()
            
            cleaned_items = []
            for item in data.get('items', []):
                cleaned_items.append({
                    'title': strip_tags(item.get('title', '')),
                    'link': item.get('link', ''),
                    'description': strip_tags(item.get('description', '')),
                    'bloggername': item.get('bloggername', ''),
                    'postdate': item.get('postdate', '')
                })
            
            return jsonify({'items': cleaned_items})
        else:
            return jsonify({'error': f'API 호출 실패 (코드: {response.status_code})', 'code': response.status_code}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# === 블로그 포스트 라우팅 ===

@app.route('/blog')
def blog_index():
    """모든 블로그 포스트 목록을 보여주는 페이지"""
    posts = get_all_posts()
    # NOTE: 'blog_index.html' 템플릿 파일이 필요합니다.
    return render_template('blog_index.html', posts=posts)

@app.route('/blog/create', methods=['GET', 'POST'])
def blog_create():
    """새로운 포스트를 작성하는 페이지 및 작성 처리"""
    if request.method == 'POST':
        title = request.form['title']
        content = request.form['content']

        if not title or not content:
            flash('제목과 내용을 모두 입력해야 합니다.', 'error')
            return render_template('blog_create.html')
        
        insert_post(title, content)
        flash('새로운 글이 성공적으로 등록되었습니다!', 'success')
        return redirect(url_for('blog_index'))
    
    # NOTE: 'blog_create.html' 템플릿 파일이 필요합니다.
    return render_template('blog_create.html')

@app.route('/blog/<int:post_id>')
def blog_post(post_id):
    """특정 블로그 포스트를 보여주는 페이지"""
    post = get_post_by_id(post_id)
    if post is None:
        flash('요청하신 글을 찾을 수 없습니다.', 'error')
        return redirect(url_for('blog_index'))
    
    # NOTE: 'blog_post.html' 템플릿 파일이 필요합니다.
    return render_template('blog_post.html', post=post)

# ========================================

if __name__ == '__main__':
    # Flask 앱 실행 전 DB 초기화
    with app.app_context():
        init_db()
    # 로컬 네트워크에서 접근 가능하도록 host='0.0.0.0' 설정 유지
    app.run(debug=True, host='0.0.0.0', port=5000)