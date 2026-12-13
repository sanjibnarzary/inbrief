import json

from supabase_db import SupabaseClient


articles = SupabaseClient().select(
    columns="id,source_url,link_key,feed_url,publisher_name,original_title,title,body,image_url,published_at,category,created_at",
    order="created_at.desc,id.desc",
)
print(json.dumps(articles, indent=2, ensure_ascii=False))
