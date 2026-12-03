<?php
/**
 * Plugin Name: Hide duplicate featured image
 * Description: 글 화면에서, 본문에 이미 있는 사진이 대표 이미지로 한 번 더 보이지 않게 한다. 대표 이미지 설정과 저장된 글은 바꾸지 않는다.
 */

add_filter('render_block_core/post-featured-image', function ($html, $block, $instance) {
    $post_id = $instance->context['postId'] ?? 0;
    // 글 하나를 보는 화면의 그 글만. 목록이나 아래쪽 '다른 글'은 건드리지 않는다.
    if (!is_singular('post') || $post_id !== get_queried_object_id()) {
        return $html;
    }
    $url = wp_get_attachment_url(get_post_thumbnail_id($post_id));
    return $url && str_contains(get_post_field('post_content', $post_id), $url) ? '' : $html;
}, 10, 3);
