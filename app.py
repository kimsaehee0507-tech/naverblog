from flask import Flask, render_template, request, jsonify, g, redirect, url_for, flash
import requests
import json
import urllib.parse
import sqlite3
from html.parser import HTMLParser

# -----------------------------------------------
# 1. Flask 앱 객체 생성 및 설정 (최상단)
# -----------------------------------------------
app = Flask(__name__)
# flash 메시지를 사용하기 위해 Secret Key 설정
app.config['SECRET_KEY'] = 'a_very_secret_key_for_flash'

# === 데이터베이스 설정 ===
DATABASE = 'search_rankings.db'

def get_db():
    """데이터베이스 연결 객체를 가져오거나 새로 생성합니다."""
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        # 튜플 대신 딕셔너리 형태로 결과를 반환하도록 설정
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
        
        # 1. search_count 테이블 생성 (기존)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS search_count (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT NOT NULL UNIQUE,
                count INTEGER NOT NULL DEFAULT 1
            )
        """)

        # 2. blog_posts 테이블 생성 (블로그 기능 추가)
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

# === 검색어 랭킹 데이터베이스 기능 (기존 유지) ===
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

# === 네이버 API 설정 (여기에 본인 키를 입력하세요) ===
NAVER_CLIENT_ID = "jWqcgS5X8aiAYft_W9y2" 
NAVER_CLIENT_SECRET = "tHufVkdsZ6"
# ===============================================

# HTML 태그 제거 및 디코딩을 위한 클래스 (기존 코드 유지)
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

# === 라우팅 및 비즈니스 로직 ===

@app.route('/')
def home():
    """메인 검색 페이지를 렌더링합니다."""
    return render_template('index.html')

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
            # flash("API 호출에 실패했습니다.", 'error') # API 호출이므로 flash 대신 JSON 응답
            return jsonify({'error': f'API 호출 실패 (코드: {response.status_code})', 'code': response.status_code}), 500
    except Exception as e:
        # flash(f"오류 발생: {str(e)}", 'error') # API 호출이므로 flash 대신 JSON 응답
        return jsonify({'error': str(e)}), 500

# === 블로그 포스트 라우팅 (추가된 부분) ===

@app.route('/blog')
def blog_index():
    """모든 블로그 포스트 목록을 보여주는 페이지"""
    posts = get_all_posts()
    return render_template('blog_index.html', posts=posts)

@app.route('/blog/create', methods=['GET', 'POST'])
def blog_create():
    """새로운 포스트를 작성하는 페이지 및 작성 처리"""
    if request.method == 'POST':
        title = request.form['title']
        content = request.form['content']

        if not title or not content:
            # 제목이나 내용이 없으면 경고 메시지와 함께 작성 페이지로 리다이렉트
            flash('제목과 내용을 모두 입력해야 합니다.', 'error')
            return render_template('blog_create.html')
        
        insert_post(title, content)
        flash('새로운 글이 성공적으로 등록되었습니다!', 'success')
        return redirect(url_for('blog_index'))
    
    return render_template('blog_create.html')

@app.route('/blog/<int:post_id>')
def blog_post(post_id):
    """특정 블로그 포스트를 보여주는 페이지"""
    post = get_post_by_id(post_id)
    if post is None:
        # 해당 ID의 포스트가 없으면 404 처리 (Flask 내장 기능 사용 가능하나, 여기서는 단순 리다이렉트)
        flash('요청하신 글을 찾을 수 없습니다.', 'error')
        return redirect(url_for('blog_index'))
        
    return render_template('blog_post.html', post=post)

# ========================================

if __name__ == '__main__':
    # Flask 앱 실행 전 DB 초기화
    with app.app_context():
        init_db()
    # 로컬 네트워크에서 접근 가능하도록 host='0.0.0.0' 설정 (선택 사항)
    app.run(debug=True, host='0.0.0.0', port=5000)