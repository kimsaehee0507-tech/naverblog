from flask import Flask, render_template, request, jsonify
import requests
import json
import urllib.parse
from html.parser import HTMLParser

# HTML 태그 제거 및 디코딩을 위한 클래스 (네이버 API 결과에 HTML 태그가 포함되어 오기 때문)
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

app = Flask(__name__)

# === 네이버 API 설정 (여기에 본인 키를 입력하세요) ===
NAVER_CLIENT_ID = "jWqcgS5X8aiAYft_W9y2" 
NAVER_CLIENT_SECRET = "tHufVkdsZ6"
# ===============================================

@app.route('/')
def home():
    """메인 페이지를 렌더링합니다."""
    return render_template('index.html')

@app.route('/search')
def search():
    """검색 요청을 처리하고 네이버 API 결과를 JSON 형태로 반환합니다."""
    keyword = request.args.get('keyword')
    if not keyword:
        return jsonify({'items': []})

    # '맛집' 키워드 추가 (사용자 의도에 맞게)
    search_query = f"맛집 {keyword}"
    
    # URL 인코딩
    enc_text = urllib.parse.quote(search_query) 
    
    # 네이버 블로그 검색 API 호출 (10개 결과, 정확도 순)
    url = f"https://openapi.naver.com/v1/search/blog.json?query={enc_text}&display=10&start=1&sort=sim"
    headers = {
        "X-Naver-Client-Id": NAVER_CLIENT_ID,
        "X-Naver-Client-Secret": NAVER_CLIENT_SECRET
    }

    try:
        response = requests.get(url, headers=headers)
        if response.status_code == 200:
            data = response.json()
            
            # HTML 태그를 제거하고 결과를 클라이언트에게 보냅니다.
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
            # API 호출 오류 시 상태 코드와 함께 반환
            return jsonify({'error': 'API 호출 실패', 'code': response.status_code}), 500
    except Exception as e:
        return jsonify({'error': str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)