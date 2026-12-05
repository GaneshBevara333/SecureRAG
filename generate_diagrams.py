import os
from PIL import Image, ImageDraw, ImageFont

os.makedirs('generated_diagrams', exist_ok=True)

def get_font(size, bold=False):
    try:
        font_name = 'arialbd.ttf' if bold else 'arial.ttf'
        return ImageFont.truetype(font_name, size)
    except:
        return ImageFont.load_default()

def draw_arrow(draw, start, end, color='#9857F9', width=4, head_len=14):
    x1, y1 = start
    x2, y2 = end
    draw.line([start, end], fill=color, width=width)
    import math
    angle = math.atan2(y2 - y1, x2 - x1)
    # arrow head
    x_h1 = x2 - head_len * math.cos(angle - math.pi / 6)
    y_h1 = y2 - head_len * math.sin(angle - math.pi / 6)
    x_h2 = x2 - head_len * math.cos(angle + math.pi / 6)
    y_h2 = y2 - head_len * math.sin(angle + math.pi / 6)
    draw.polygon([(x2, y2), (x_h1, y_h1), (x_h2, y_h2)], fill=color)

# DIAGRAM 1: End-to-End SecureRAG Architecture
def generate_diagram_1():
    img = Image.new('RGBA', (1200, 900), '#120B24')
    draw = ImageDraw.Draw(img)
    
    # Outer container border
    draw.rounded_rectangle([20, 20, 1180, 880], radius=24, outline='#3B315E', width=3)
    
    # Header tag
    draw.rounded_rectangle([50, 45, 330, 85], radius=10, fill='#251846', outline='#9857F9', width=2)
    draw.text((65, 53), 'END-TO-END WORKFLOW', font=get_font(20, True), fill='#D84CFF')
    
    # Box 1: User & Query Context
    draw.rounded_rectangle([60, 120, 540, 310], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((85, 140), '01  Client & Authentication', font=get_font(24, True), fill='#FFFFFF')
    draw.text((85, 180), '• Fast JWT token & Hashed API Key (sec_...)', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 215), '• User ID, Org ID & Team Membership context', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 250), '• Per-User Token Bucket Rate Limiting (429)', font=get_font(19), fill='#B6ACCB')
    
    # Box 2: SQL-Level ACL Retrieval Engine
    draw.rounded_rectangle([60, 360, 1140, 580], radius=16, fill='#1F143D', outline='#D84CFF', width=3)
    draw.text((85, 380), '02  Zero-Trust SQL Retrieval (In-Database ACL)', font=get_font(24, True), fill='#FFFFFF')
    draw.rounded_rectangle([85, 420, 1115, 490], radius=10, fill='#0D081A', outline='#6C5299', width=2)
    draw.text((105, 435), 'WHERE c.org_id = :org_id AND (:is_admin OR d.owner_id = :uid OR d.visibility = \'org\' ...)', font=get_font(20, True), fill='#00FFA3')
    draw.text((85, 510), '• Enforces permissions at SQL query execution — unauthorized documents NEVER load into memory', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 540), '• Direct 404 response on forbidden document queries (Prevents existence enumeration)', font=get_font(19), fill='#B6ACCB')
    
    # Box 3: LLM Answer & Verification
    draw.rounded_rectangle([60, 630, 540, 840], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((85, 650), '03  Grounded Synthesis', font=get_font(24, True), fill='#FFFFFF')
    draw.text((85, 690), '• Primary LLM: Groq (Llama-3.3-70B)', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 725), '• Source citations with chunk IDs & scores', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 760), '• Prompt injection defense via strict context', font=get_font(19), fill='#B6ACCB')
    
    # Box 4: Security Shield Box on right
    draw.rounded_rectangle([620, 120, 1140, 310], radius=16, fill='#1F143D', outline='#9857F9', width=3)
    draw.text((645, 140), 'Security Boundary Guarantee', font=get_font(24, True), fill='#FFFFFF')
    draw.text((645, 180), '✓ Cross-tenant data isolation strictly verified', font=get_font(19), fill='#00FFA3')
    draw.text((645, 215), '✓ Zero post-retrieval filtering leaks', font=get_font(19), fill='#00FFA3')
    draw.text((645, 250), '✓ SHA-256 user-bound response caching', font=get_font(19), fill='#00FFA3')
    
    # Box 5: Automated Eval Box on right bottom
    draw.rounded_rectangle([620, 630, 1140, 840], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((645, 650), '04  Continuous Observability', font=get_font(24, True), fill='#FFFFFF')
    draw.text((645, 690), '• Logs latency, prompt/completion tokens', font=get_font(19), fill='#DCD7E5')
    draw.text((645, 725), '• User thumbs up/down feedback collection', font=get_font(19), fill='#DCD7E5')
    draw.text((645, 760), '• Auto-promotes failures to regression evals', font=get_font(19), fill='#B6ACCB')

    # Connecting arrows
    draw_arrow(draw, (300, 310), (300, 360), '#D84CFF', 4)
    draw_arrow(draw, (300, 580), (300, 630), '#D84CFF', 4)
    draw_arrow(draw, (540, 735), (620, 735), '#9857F9', 4)

    img.save('generated_diagrams/diagram1_overview.png')
    print('Generated diagram 1')

# DIAGRAM 2: Hybrid Search & Local Reranking
def generate_diagram_2():
    img = Image.new('RGBA', (1200, 900), '#120B24')
    draw = ImageDraw.Draw(img)
    
    draw.rounded_rectangle([20, 20, 1180, 880], radius=24, outline='#3B315E', width=3)
    
    draw.rounded_rectangle([50, 45, 340, 85], radius=10, fill='#251846', outline='#9857F9', width=2)
    draw.text((65, 53), 'HYBRID RETRIEVAL PIPELINE', font=get_font(20, True), fill='#D84CFF')
    
    # Dense Search Branch (Left)
    draw.rounded_rectangle([60, 130, 560, 310], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((85, 150), 'Dense Vector Retrieval', font=get_font(24, True), fill='#FFFFFF')
    draw.text((85, 190), '• pgvector HNSW Index (Cosine Distance)', font=get_font(19), fill='#00FFA3')
    draw.text((85, 225), '• BAAI/bge-small-en-v1.5 (384-dimensional)', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 260), '• Embeddings run locally on CPU (No paid API)', font=get_font(19), fill='#B6ACCB')
    
    # Sparse Search Branch (Right)
    draw.rounded_rectangle([640, 130, 1140, 310], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((665, 150), 'Sparse Full-Text Search', font=get_font(24, True), fill='#FFFFFF')
    draw.text((665, 190), '• PostgreSQL GIN Index on tsvector', font=get_font(19), fill='#00FFA3')
    draw.text((665, 225), '• BM25-equivalent exact keyword match', font=get_font(19), fill='#DCD7E5')
    draw.text((665, 260), '• Catches acronyms, IDs & specific terms', font=get_font(19), fill='#B6ACCB')
    
    # Reciprocal Rank Fusion (Middle)
    draw.rounded_rectangle([260, 370, 940, 520], radius=16, fill='#251846', outline='#D84CFF', width=3)
    draw.text((285, 390), 'Reciprocal Rank Fusion (RRF)', font=get_font(24, True), fill='#FFFFFF')
    draw.text((285, 430), 'Score = Σ [ 1 / (60 + rank_dense) ] + [ 1 / (60 + rank_sparse) ]', font=get_font(20, True), fill='#00FFA3')
    draw.text((285, 470), '• Blends semantic meaning with exact lexical precision (Top 20 candidates)', font=get_font(19), fill='#DCD7E5')
    
    # Local Cross-Encoder Reranking (Bottom)
    draw.rounded_rectangle([160, 590, 1040, 780], radius=16, fill='#1F143D', outline='#9857F9', width=3)
    draw.text((185, 610), 'Local Cross-Encoder Reranker', font=get_font(24, True), fill='#FFFFFF')
    draw.text((185, 650), '• Model: cross-encoder/ms-marco-MiniLM-L-6-v2 (Zero API cost)', font=get_font(19), fill='#00FFA3')
    draw.text((185, 685), '• Deep query-chunk attention scores top 20 candidate passages', font=get_font(19), fill='#DCD7E5')
    draw.text((185, 720), '• Delivers Top 5 highest relevance chunks directly to LLM context', font=get_font(19), fill='#DCD7E5')
    
    # Badge at bottom
    draw.rounded_rectangle([380, 810, 820, 855], radius=10, fill='#0D081A', outline='#6C5299', width=2)
    draw.text((400, 820), '100% Local Inference · Zero API Lock-In', font=get_font(18, True), fill='#D84CFF')

    # Arrows
    draw_arrow(draw, (310, 310), (450, 370), '#9857F9', 4)
    draw_arrow(draw, (890, 310), (750, 370), '#9857F9', 4)
    draw_arrow(draw, (600, 520), (600, 590), '#D84CFF', 4)

    img.save('generated_diagrams/diagram2_hybrid.png')
    print('Generated diagram 2')

# DIAGRAM 3: Resilience, Failover & Automated Evals
def generate_diagram_3():
    img = Image.new('RGBA', (1200, 900), '#120B24')
    draw = ImageDraw.Draw(img)
    
    draw.rounded_rectangle([20, 20, 1180, 880], radius=24, outline='#3B315E', width=3)
    
    draw.rounded_rectangle([50, 45, 370, 85], radius=10, fill='#251846', outline='#9857F9', width=2)
    draw.text((65, 53), 'PRODUCTION RESILIENCE & EVALS', font=get_font(20, True), fill='#D84CFF')
    
    # Left: Response Cache
    draw.rounded_rectangle([60, 130, 560, 330], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((85, 150), 'User-Scoped Response Cache', font=get_font(24, True), fill='#FFFFFF')
    draw.text((85, 190), '• Key: SHA-256(user_id + q + corpus_v)', font=get_font(19, True), fill='#00FFA3')
    draw.text((85, 230), '• Prevents User B from reading User A answers', font=get_font(19), fill='#DCD7E5')
    draw.text((85, 265), '• Instant invalidation: doc upload/delete bumps version', font=get_font(19), fill='#B6ACCB')
    
    # Right: LLM Provider Fallback
    draw.rounded_rectangle([640, 130, 1140, 330], radius=16, fill='#1F143D', outline='#D84CFF', width=3)
    draw.text((665, 150), 'LLM Provider Fallback', font=get_font(24, True), fill='#FFFFFF')
    draw.text((665, 190), 'Primary: Groq (Llama-3.3-70B)', font=get_font(19, True), fill='#FFFFFF')
    draw.text((665, 225), 'Fallback: Gemini Flash (via LangChain)', font=get_font(19, True), fill='#00FFA3')
    draw.text((665, 260), '• Triggers seamlessly on 429 rate limit or timeout', font=get_font(19), fill='#DCD7E5')
    
    # Bottom: Automated Regression Eval Loop
    draw.rounded_rectangle([60, 410, 1140, 830], radius=16, fill='#1A1235', outline='#9857F9', width=3)
    draw.text((85, 430), 'Automated Regression Evaluation Loop', font=get_font(26, True), fill='#FFFFFF')
    
    # 3 mini metric cards inside
    # Card 1: Hit@k
    draw.rounded_rectangle([90, 480, 400, 640], radius=12, fill='#251846', outline='#6C5299', width=2)
    draw.text((115, 500), 'Hit@k Metric', font=get_font(22, True), fill='#00FFA3')
    draw.text((115, 540), '• Measures if ground truth', font=get_font(18), fill='#DCD7E5')
    draw.text((115, 570), '  document exists in Top-K', font=get_font(18), fill='#DCD7E5')
    draw.text((115, 600), '• Tested across all 3 modes', font=get_font(18), fill='#B6ACCB')
    
    # Card 2: MRR
    draw.rounded_rectangle([440, 480, 760, 640], radius=12, fill='#251846', outline='#6C5299', width=2)
    draw.text((465, 500), 'MRR (Mean Recip Rank)', font=get_font(22, True), fill='#00FFA3')
    draw.text((465, 540), '• Evaluates exact rank of', font=get_font(18), fill='#DCD7E5')
    draw.text((465, 570), '  correct chunk in results', font=get_font(18), fill='#DCD7E5')
    draw.text((465, 600), '• Proves reranker gains', font=get_font(18), fill='#B6ACCB')
    
    # Card 3: Faithfulness
    draw.rounded_rectangle([800, 480, 1110, 640], radius=12, fill='#251846', outline='#6C5299', width=2)
    draw.text((825, 500), 'Faithfulness Judge', font=get_font(22, True), fill='#00FFA3')
    draw.text((825, 540), '• LLM-as-a-judge score', font=get_font(18), fill='#DCD7E5')
    draw.text((825, 570), '• Verifies 0 hallucinations', font=get_font(18), fill='#DCD7E5')
    draw.text((825, 600), '• Cached with backoff', font=get_font(18), fill='#B6ACCB')
    
    # Eval footer bar
    draw.rounded_rectangle([90, 670, 1110, 790], radius=12, fill='#0D081A', outline='#D84CFF', width=2)
    draw.text((115, 690), 'Feedback-to-Eval Pipeline:', font=get_font(20, True), fill='#D84CFF')
    draw.text((115, 725), 'Every negative user thumb (-1) can be converted with 1 click into a permanent golden eval test case,', font=get_font(18), fill='#FFFFFF')
    draw.text((115, 755), 'preventing performance regressions across future code, embedding, or prompt releases.', font=get_font(18), fill='#DCD7E5')

    img.save('generated_diagrams/diagram3_resilience.png')
    print('Generated diagram 3')

generate_diagram_1()
generate_diagram_2()
generate_diagram_3()
